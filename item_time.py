"""Thời điểm đăng hiệu lực của tin (không gọi mạng, không gọi AI).

Quy tắc thống nhất cho MỌI nguồn (RSS/Atom, Google News, trang web, proxy/API, Telegram, GDELT):

1. Ngày + giờ + múi giờ xác định được  -> published_at = thời điểm đó, effective = published_at.
2. Chỉ có ngày (không có giờ)           -> effective = thời điểm bot phát hiện (không tự gán 00:00).
3. Không có ngày giờ                    -> effective = thời điểm bot phát hiện.
4. Dữ liệu sai / không phân tích được / ở tương lai vô lý -> effective = thời điểm bot phát hiện + ghi cờ lỗi.

Các trường trên mỗi tin:
- published_at            : giờ đăng do NGUỒN cung cấp (epoch giây) hoặc None. Không bao giờ là giờ suy diễn.
- published_raw           : chuỗi thời gian gốc của nguồn (phục vụ kiểm toán), hoặc None.
- discovered_at           : lúc bot thu thập được bài trong lần quét hiện tại.
- first_discovered_at     : lúc bot phát hiện bài LẦN ĐẦU (lưu bền); chỉ có khi nguồn không cho giờ đăng chính xác.
                            Dùng để nhiều lần quét/cache cùng một bài không làm mới tuổi tin (T11).
- effective_published_at  : mốc dùng để tính tuổi tin. `ts` được đặt bằng đúng giá trị này (tương thích ngược).
- time_basis              : "source" | "discovered" | "date_noon" | "gdelt_index_seen" | "state_first_seen".
- time_flags              : danh sách cờ (date_only, midnight_placeholder, no_time, invalid_time, future_time, tz_assumed_utc...).

Tin chỉ có ngày (múi giờ không quan trọng): nếu NGÀY đó đã trước ngày bot phát hiện (tính theo giờ VN) thì coi bài
đăng lúc 12:00 ngày đó; nếu là ngày phát hiện (hôm nay) hoặc sau đó thì lấy thời điểm phát hiện (ví dụ 09/12 phát hiện lúc
15:30 -> 15:30 ngày 09/12). Nhờ vậy bài chỉ có ngày nhưng đã cũ không biến thành tin mới.
"""
import email.utils
import re
from datetime import UTC, date, datetime, timedelta, timezone
from urllib.parse import urlparse

FUTURE_TOLERANCE_SEC = 600          # lệch đồng hồ cho phép: giờ đăng > bây giờ + 10 phút là bất hợp lý
VN_TZ = timezone(timedelta(hours=7))   # ngày của tin chỉ có ngày được so với ngày phát hiện theo giờ VN (múi giờ nguồn bỏ qua)
DATE_ONLY_NOON_HOUR = 12               # ngày đã cũ -> coi là 12:00 ngày đó

_TIME_RE = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?::(\d{2}))?(?![\d:])")
_TZ_RE = re.compile(r"(?:^|[\s\d.])(Z|UTC|GMT|UT|[ECMP][SD]T|[+-]\d{2}:?\d{2})(?![A-Za-z])")
_OFFSET_RE = re.compile(r"(?:^|[\s\d.])([+-])(\d{2}):?(\d{2})(?!\d)")
_PM_RE = re.compile(r"\b([ap])\.?m\b", re.IGNORECASE)
_CLOCK_AMPM_RE = re.compile(r"(?<![\d:])\d{1,2}:\d{2}(?::\d{2})?\s*([ap])\.?m\b\.?", re.IGNORECASE)


_ICT_RE = re.compile(r"(?<![A-Za-z])(?:ICT|WIB)(?![A-Za-z])|(?<=:\d\d )\+07\s*$")


def _normalize_ict(s):
    """ICT/WIB và '+07' (không có phút) -> '+0700': parsedate_tz không biết các dạng này và coi là UTC."""
    return _ICT_RE.sub("+0700", s)


def _offset_seconds(tail):
    """Độ lệch UTC (giây) nếu chuỗi ghi rõ dạng +hh:mm; Z/UTC/GMT = 0; không rõ -> None."""
    m = _OFFSET_RE.search(tail)
    if m:
        sign = -1 if m.group(1) == "-" else 1
        return sign * (int(m.group(2)) * 3600 + int(m.group(3)) * 60)
    if re.search(r"(?:^|[\s\d.])(Z|UTC|GMT|UT)(?![A-Za-z])", tail):
        return 0
    return None


def parse_raw_datetime(raw):
    """Phân tích chuỗi thời gian thô thành epoch giây (UTC) hoặc None. Không tự đoán múi giờ cho chuỗi
    thiếu múi giờ: chuỗi như vậy được tính là UTC (đúng như feedparser) và được cờ tz_assumed_utc báo ở classify()."""
    s = str(raw or "").strip()
    if not s:
        return None
    fixed = _normalize_ict(s)
    if fixed != s:
        s = fixed
        iso = re.fullmatch(r"(\d{4}-\d\d-\d\d[ T]\d\d:\d\d(?::\d\d)?)\s*\+0700", s)
        if iso:
            s = iso.group(1) + "+07:00"
    try:
        # parsedate_tz bỏ qua AM/PM ("3:05 pm" -> 03:05) và còn coi "PM" là múi giờ, nuốt mất "+0700" phía sau:
        # bỏ dấu AM/PM trước khi phân tích rồi tự đổi giờ sang 24h.
        ampm = _CLOCK_AMPM_RE.search(s)
        parse_s = s[:ampm.start(1)] + s[ampm.end():] if ampm else s
        tup = email.utils.parsedate_tz(parse_s)
        if tup is not None and tup[0] >= 1970:
            hh = tup[3]
            if ampm and 1 <= hh <= 12:
                hh = hh % 12 + (12 if ampm.group(1).lower() == "p" else 0)
            offset = tup[9] or 0   # thiếu múi giờ -> UTC như nhánh ISO bên dưới; classify() ghi cờ tz_assumed_utc
            return int(email.utils.mktime_tz(tup[:3] + (hh,) + tup[4:9] + (offset,)))
    except (TypeError, ValueError, OverflowError, IndexError):
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00") if s.endswith("Z") else s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp())


def classify(raw, parsed_ts=None, precise=False):
    """Phân loại chuỗi thời gian của nguồn.

    Trả về dict:
      kind: "exact" | "date_only" | "none" | "invalid"
      ts: epoch giây (chỉ khi kind == "exact")
      date: ngày ghi trong nguồn, dạng "YYYY-MM-DD" (chỉ khi kind == "date_only")
      flags: list cờ
      raw: chuỗi gốc đã cắt gọn hoặc None
    `parsed_ts` là kết quả của bộ phân tích có sẵn (vd feedparser) nếu có; dùng để biết ngày khi chuỗi lạ.
    `precise=True` cho nguồn luôn cho giờ chính xác đến giây (Telegram): 00:00:00 là giờ thật, không phải giờ giả.
    """
    s = None if raw is None else str(raw).strip()
    out = {"kind": "none", "ts": None, "flags": [], "raw": s[:120] if s else None}
    if not s:
        if parsed_ts is not None:
            # bộ phân tích có giờ nhưng không còn chuỗi gốc để kiểm: giữ hành vi cũ (tin cậy bộ phân tích)
            out.update(kind="exact", ts=int(parsed_ts))
            out["flags"].append("raw_missing")
        else:
            out["flags"].append("no_time")
        return out
    if _normalize_ict(s) != s:
        parsed_ts, s = None, _normalize_ict(s)   # feedparser đã đoán UTC cho ICT/WIB: tính lại từ chuỗi gốc
    if _CLOCK_AMPM_RE.search(s):
        parsed_ts = None                         # feedparser coi AM/PM là múi giờ và nuốt +0700: tính lại từ chuỗi gốc
    ts = int(parsed_ts) if parsed_ts is not None else parse_raw_datetime(s)
    if ts is None:
        out.update(kind="invalid")
        out["flags"].append("invalid_time")
        return out
    m = _TIME_RE.search(s)
    if not m:
        # có ngày nhưng không có giờ: bộ phân tích (feedparser...) đã tự gán 00:00 UTC -> bỏ giờ giả đó
        out.update(kind="date_only", date=datetime.fromtimestamp(ts, UTC).date().isoformat())
        out["flags"].append("date_only")
        return out
    hh, mm, ss = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    pm = _PM_RE.search(s[m.end():])
    if pm and hh == 12:
        hh = 0 if pm.group(1).lower() == "a" else 12
    elif pm and pm.group(1).lower() == "p" and hh < 12:
        hh += 12
    tail = s[m.end():]
    has_tz = bool(_TZ_RE.search(tail))
    if hh == 0 and mm == 0 and ss == 0 and not precise:
        # 00:00:00 đúng từng giây: dấu hiệu CMS chỉ lưu ngày rồi điền giờ giả -> coi như chỉ có ngày
        offset = _offset_seconds(tail) if has_tz else 0
        written = datetime.fromtimestamp(ts + (offset or 0), UTC).date()   # ngày như nguồn viết
        out.update(kind="date_only", date=written.isoformat())
        out["flags"] += ["date_only", "midnight_placeholder"]
        return out
    out.update(kind="exact", ts=ts)
    if not has_tz:
        out["flags"].append("tz_assumed_utc")   # nguồn thiếu múi giờ; bộ phân tích xử lý như UTC (hành vi cũ, không đoán thêm)
    return out


_BING_DAY_ONLY_RE = re.compile(r"\b16:00:00\s*(?:GMT|UTC|\+0000)\s*$", re.IGNORECASE)
INDEX_TZ = timezone(timedelta(hours=8))


def index_day_only(raw, parsed_ts=None):
    """Bing News RSS ghi 16:00:00 GMT (0 giờ UTC+8) khi chỉ biết NGÀY lập chỉ mục. Trả chuỗi ngày 'YYYY-MM-DD', không thì None.
    22/12: classify() chỉ nhận ra 00:00:00 nên coi giờ giả này là giờ đăng thật, bài cũ được lập chỉ mục lại thành tin mới."""
    if not _BING_DAY_ONLY_RE.search(str(raw or "")):
        return None
    ts = parsed_ts if parsed_ts is not None else parse_raw_datetime(raw)
    return None if ts is None else datetime.fromtimestamp(int(ts), INDEX_TZ).date().isoformat()


def resolve(src, discovered_at, first_discovered_at=None):
    """Áp dụng quy tắc ưu tiên. `src` là kết quả classify(). Trả về dict các trường thời gian của tin."""
    disc = float(discovered_at)
    base = float(first_discovered_at) if first_discovered_at is not None else disc
    base = min(base, disc)
    flags = list(src.get("flags") or [])
    res = {"published_at": None, "published_raw": src.get("raw"), "discovered_at": disc}
    kind = src.get("kind")
    if kind == "exact":
        ts = float(src["ts"])
        if ts > disc + FUTURE_TOLERANCE_SEC:
            # giờ đăng ở tương lai vô lý: không tin, không sửa múi giờ; dùng lúc phát hiện và ghi lỗi dữ liệu
            flags.append("future_time")
            res.update(effective_published_at=base, time_basis="discovered")
        else:
            res.update(published_at=ts, effective_published_at=ts, time_basis="source")
    elif kind == "date_only":
        eff, basis = base, "discovered"
        try:
            day = datetime.fromisoformat(str(src.get("date"))).date()
        except ValueError:
            day = None
        if day is not None and day < datetime.fromtimestamp(base, VN_TZ).date():
            # ngày đã cũ (trước ngày phát hiện): coi là 12:00 ngày đó, không biến bài cũ thành tin mới
            noon = datetime(day.year, day.month, day.day, DATE_ONLY_NOON_HOUR, tzinfo=VN_TZ).timestamp()
            eff, basis = min(noon, base), "date_noon"
            flags.append("date_only_past_day")
        res.update(effective_published_at=eff, time_basis=basis)
    else:
        res.update(effective_published_at=base, time_basis="discovered")
    if res["time_basis"] != "source" and first_discovered_at is not None:
        res["first_discovered_at"] = base
    res["time_flags"] = flags
    return res


def apply(item, fields):
    """Ghi các trường thời gian vào tin; `ts` = effective_published_at để mọi chỗ dùng ts vẫn đúng."""
    item.update(fields)
    item["ts"] = fields["effective_published_at"]
    return item


def stamp_feed_entry(item, raw, parsed_ts, discovered_at, first_discovered_at=None, precise=False):
    """RSS/Atom/Google News/proxy/Telegram: phân loại chuỗi thời gian của nguồn rồi gán trường cho tin."""
    src = classify(raw, parsed_ts, precise)
    if src["kind"] in ("none", "invalid"):
        url_day = extract_url_date(item.get("real_link") or item.get("link") or item.get("url"))
        if url_day is not None:
            src = {"kind": "date_only", "date": url_day.isoformat(), "flags": ["url_date"], "raw": raw}
    return apply(item, resolve(src, discovered_at, first_discovered_at))


_URL_DATE_RE = re.compile(
    r"/(?:((?:19|20)\d{2})[/-](0?[1-9]|1[0-2])[/-](0?[1-9]|[12]\d|3[01])(?:/|$|[?#_-])"
    r"|((?:19|20)\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?:/|$))"
)


def extract_url_date(url):
    """Trích ngày (date) hợp lệ từ đường dẫn URL (vd /2019/10/01/ hoặc /20261214/); không có trả None."""
    if not url:
        return None
    try:
        path = urlparse(str(url)).path or ""
    except ValueError:
        return None
    m = _URL_DATE_RE.search(path)
    if not m:
        return None
    y, mo, d = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(4), m.group(5), m.group(6))
    try:
        return date(int(y), int(mo), int(d))
    except ValueError:
        return None


def stamp_state_first_seen(item, first_seen_ts, discovered_at, bootstrap=False):
    """Nguồn không có giờ đăng (trang web theo dõi bằng sổ link): mốc là LẦN ĐẦU bot thấy link, lưu bền trong state.
    Không lấy lúc quét hiện tại để cùng một link không 'mới lại' mỗi vòng quét (T11).
    Nếu URL chứa ngày trong quá khứ (/YYYY/MM/DD/), neo về 12:00 VN ngày đó để không biến bài cũ thành tin mới."""
    flags = ["no_time"] + (["bootstrap_backdated"] if bootstrap else [])
    eff = int(first_seen_ts)
    basis = "state_first_seen"
    url_day = extract_url_date(item.get("link") or item.get("real_link"))
    if url_day is not None and url_day < datetime.fromtimestamp(float(first_seen_ts), VN_TZ).date():
        noon = datetime(url_day.year, url_day.month, url_day.day, DATE_ONLY_NOON_HOUR, tzinfo=VN_TZ).timestamp()
        eff = min(noon, float(first_seen_ts))
        basis = "date_noon"
        flags.append("url_date_past_day")
    fields = {"published_at": None, "published_raw": None, "discovered_at": float(discovered_at),
              "first_discovered_at": int(first_seen_ts), "effective_published_at": eff,
              "time_basis": basis, "time_flags": flags}
    return apply(item, fields)


def stamp_index_seen(item, seen_ts, discovered_at):
    """GDELT: seendate là lúc CHỈ MỤC thấy bài, không phải giờ xuất bản. Giữ nguyên làm mốc tuổi (chặt hơn, xem
    GDELT_MAX_AGE_HOURS) và KHÔNG thay bằng lúc bot quét, để bài cũ mới được chỉ mục không thành tin mới."""
    url_day = extract_url_date(item.get("real_link") or item.get("link") or item.get("url"))
    if url_day is not None and url_day < datetime.fromtimestamp(float(discovered_at), VN_TZ).date():
        noon = datetime(url_day.year, url_day.month, url_day.day, DATE_ONLY_NOON_HOUR, tzinfo=VN_TZ).timestamp()
        effective, basis, flags = min(noon, float(seen_ts)), "date_noon", ["index_seen_not_published", "url_date_past_day"]
    else:
        effective, basis, flags = float(seen_ts), "gdelt_index_seen", ["index_seen_not_published"]
    fields = {"published_at": None, "published_raw": None, "discovered_at": float(discovered_at),
              "effective_published_at": effective, "time_basis": basis, "time_flags": flags}
    return apply(item, fields)


__all__ = [
    "FUTURE_TOLERANCE_SEC",
    "apply",
    "classify",
    "parse_raw_datetime",
    "resolve",
    "stamp_feed_entry",
    "stamp_index_seen",
    "stamp_state_first_seen",
]
