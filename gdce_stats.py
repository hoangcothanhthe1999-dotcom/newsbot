"""GDCE – cổng thống kê thương mại quốc tế (stats.customs.gov.kh): trang dựng bằng JS nên bộ đọc HTML không thấy gì.
Cổng có danh sách bản công bố dạng JSON công khai; module này biến mỗi tháng thành một tin.
Quy tắc: chỉ GET công khai, không đăng nhập, không vượt cơ chế chặn. Nếu tải Excel bị từ chối thì tin chỉ báo
"đã công bố" kèm link, không kèm số."""
import hashlib
import time
import zipfile
from datetime import date, timedelta, timezone
from io import BytesIO
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import item_time

HOST = "stats.customs.gov.kh"
HOME = "https://stats.customs.gov.kh/en"
LIST_URL = (f"https://{HOST}/api/publicationRelease/all?sortBy=refYear,refMonth,excelFn,flow"
            "&sortDirection=DESC,DESC,ASC,DESC&pageNo=1&pageSize=12&locale=en")
DOWNLOAD_URL = f"https://{HOST}/api/file/download"
_M = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS = {"m": _M}
VN_TZ = timezone(timedelta(hours=7))


def is_gdce_stats(url):
    try:
        return (urlparse(url or "").hostname or "") == HOST
    except ValueError:
        return False


def _month_key(rel):
    return int(rel["refYear"]), int(rel["refMonth"])


def pick_country_releases(releases):
    """Từ danh sách bản công bố: {(năm, tháng): {"EX": rel, "IM": rel, "published": "YYYY-MM-DD"}}.
    Chỉ lấy báo cáo top 20 nước (mã TSC) của xuất khẩu và nhập khẩu."""
    months = {}
    for rel in releases or []:
        try:
            key = _month_key(rel)
        except (KeyError, TypeError, ValueError):
            continue
        slot = months.setdefault(key, {})
        slot["published"] = max(slot.get("published", ""), str(rel.get("publishedDate") or ""))
        if rel.get("excelFn") == "TSC" and rel.get("flow") in ("EX", "IM") and rel.get("excelPath"):
            slot[rel["flow"]] = rel
    return {k: v for k, v in months.items() if "EX" in v or "IM" in v}


def _col_index(ref):
    letters = "".join(ch for ch in (ref or "") if ch.isalpha()).upper()
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n or None


def total_row(xlsx_bytes):
    """Đọc dòng 'Total:' của file Excel top 20 nước. Trả dict hoặc None khi cấu trúc lạ."""
    try:
        zf = zipfile.ZipFile(BytesIO(xlsx_bytes))
        strings = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", _NS):
                strings.append("".join(t.text or "" for t in si.iter(f"{{{_M}}}t")))
        sheet = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        for row in sheet.iter(f"{{{_M}}}row"):
            vals = []
            cols = []
            for c in row.findall("m:c", _NS):
                v = c.find("m:v", _NS)
                if v is None or v.text is None:
                    continue
                cols.append(_col_index(c.get("r")))
                vals.append(strings[int(v.text)] if c.get("t") == "s" else v.text)
            if vals and vals[0].strip().lower().startswith("total"):
                used = [i for i in cols[:11] if i is not None]
                if used and used != list(range(used[0], used[0] + len(used))):
                    return None   # có ô trống giữa dòng: các cột phía sau đã lệch
                nums = [float(x) for x in vals[1:]]
                # [tháng-năm trước, tỷ trọng, tháng-năm nay, tỷ trọng, %đổi, lũy kế trước, tỷ trọng, lũy kế nay, tỷ trọng, %đổi]
                if len(nums) >= 10:
                    return {"month_prev": nums[0], "month": nums[2], "month_chg": nums[4],
                            "ytd_prev": nums[5], "ytd": nums[7], "ytd_chg": nums[9]}
                return None
    except Exception:
        return None
    return None


def _usd_bn(thousand_usd):
    return f"{thousand_usd / 1_000_000:.2f}".replace(".", ",")


def _pct(x):
    return f"{x * 100:+.1f}".replace(".", ",") + "%"


def _flow_text(label, t):
    return (f"{label} {_usd_bn(t['month'])} tỷ USD ({_pct(t['month_chg'])} so cùng kỳ), "
            f"lũy kế {_usd_bn(t['ytd'])} tỷ USD ({_pct(t['ytd_chg'])})")


def build_title(year, month, totals):
    """totals: {"EX": dict|None, "IM": dict|None}. Không có số thì chỉ báo đã công bố."""
    head = f"Hải quan Campuchia công bố thống kê thương mại tháng {month}/{year} (số tạm tính)"
    parts = []
    if totals.get("EX"):
        parts.append(_flow_text("xuất khẩu", totals["EX"]))
    if totals.get("IM"):
        parts.append(_flow_text("nhập khẩu", totals["IM"]))
    return head + (": " + "; ".join(parts) if parts else "")


def _published_date(date_str):
    """Ngày công bố "YYYY-MM-DD" hợp lệ hoặc None. API chỉ cho NGÀY, không có giờ: không dựng giờ giả (trước đây 08:00 VN)."""
    try:
        return date.fromisoformat(str(date_str)[:10]).isoformat()
    except ValueError:
        return None


def make_items(months, totals_by_month, source_name="Tổng cục Hải quan Campuchia (GDCE)"):
    items = []
    for (year, month), slot in sorted(months.items(), reverse=True):
        link = f"{HOME}#{year}-{month:02d}"
        title = build_title(year, month, totals_by_month.get((year, month), {}))
        items.append({
            "id": hashlib.sha1(link.encode()).hexdigest()[:16], "title": title, "link": HOME,
            "desc": "Nguồn: GDCE, International Merchandise Trade Statistics. Số liệu tạm tính, có thể được điều chỉnh.",
            "source": source_name, "domain": HOST,
            "gnews": False, "vn": False, "lang": "en", "official": True,
        })
        # chỉ có ngày -> effective = lúc phát hiện (bot.py ghi đè bằng mốc phát hiện LẦN ĐẦU lưu bền để quét lại không làm mới)
        item_time.stamp_feed_entry(items[-1], _published_date(slot.get("published", "")), None, time.time())
    return items


def fetch_items(http_get, latest_only=True):
    """http_get(url, **kw) -> response có status_code/json()/content. Mọi lỗi mạng để caller xử lý."""
    r = http_get(LIST_URL, timeout=20, headers={"Accept": "application/json"})
    r.raise_for_status()
    releases = (r.json().get("data") or {}).get("contents") or []
    months = pick_country_releases(releases)
    if latest_only and months:
        newest = max(months)
        months = {newest: months[newest]}
    totals_by_month = {}
    for key, slot in months.items():
        totals = {}
        for flow in ("EX", "IM"):
            rel = slot.get(flow)
            if not rel:
                continue
            try:
                fr = http_get(DOWNLOAD_URL, timeout=30, params={
                    "filePath": rel["excelPath"], "filename": rel["excelPath"].rsplit("/", 1)[-1]})
                if fr.status_code == 200 and fr.content[:2] == b"PK":
                    totals[flow] = total_row(fr.content)
            except Exception:
                totals[flow] = None
        totals_by_month[key] = totals
    return make_items(months, totals_by_month)

