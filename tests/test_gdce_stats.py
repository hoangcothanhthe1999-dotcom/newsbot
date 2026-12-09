"""GDCE stats: cổng JS, đọc danh sách bản công bố JSON; có số khi tải được Excel, không thì chỉ báo đã công bố."""
import io
import zipfile

import gdce_stats

REL = [
    {"refYear": 2026, "refMonth": 10, "flow": None, "excelFn": "TBSC", "excelPath": "/p/TBSC.xlsx", "publishedDate": "2026-11-10"},
    {"refYear": 2026, "refMonth": 10, "flow": "IM", "excelFn": "TSC", "excelPath": "/p/TSC-IM.xlsx", "publishedDate": "2026-11-10"},
    {"refYear": 2026, "refMonth": 10, "flow": "EX", "excelFn": "TSC", "excelPath": "/p/TSC-EX.xlsx", "publishedDate": "2026-11-10"},
    {"refYear": 2026, "refMonth": 9, "flow": "EX", "excelFn": "TSC", "excelPath": "/p/TSC-EX9.xlsx", "publishedDate": "2026-10-09"},
]


def _xlsx(total_cells):
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    cells = "".join(f"<c><v>{v}</v></c>" if not isinstance(v, str) else f'<c t="s"><v>{0}</v></c>' for v in total_cells)
    sheet = f'<worksheet {ns}><sheetData><row>{cells}</row></sheetData></worksheet>'
    ss = f'<sst {ns}><si><t>Total:</t></si></sst>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/sharedStrings.xml", ss)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return buf.getvalue()


TOTAL = ["Total:", 2561404.77, 1, 2898990.52, 1, 0.1318, 24902678.6, 1, 29989425.88, 1, 0.2043]


def test_pick_country_releases_groups_by_month():
    m = gdce_stats.pick_country_releases(REL)
    assert set(m) == {(2026, 10), (2026, 9)}
    assert m[(2026, 10)]["EX"]["excelPath"] == "/p/TSC-EX.xlsx"
    assert m[(2026, 10)]["IM"]["excelPath"] == "/p/TSC-IM.xlsx"


def test_total_row_parses():
    t = gdce_stats.total_row(_xlsx(TOTAL))
    assert t is not None
    assert round(t["month"]) == 2898991 and round(t["ytd_chg"], 4) == 0.2043


def test_total_row_bad_file_returns_none():
    assert gdce_stats.total_row(b"not a zip") is None


def test_title_with_numbers():
    t = gdce_stats.total_row(_xlsx(TOTAL))
    title = gdce_stats.build_title(2026, 10, {"EX": t})
    assert "tháng 10/2026" in title and "xuất khẩu 2,90 tỷ USD (+13,2% so cùng kỳ)" in title
    assert "lũy kế 29,99 tỷ USD (+20,4%)" in title


def test_title_without_numbers_still_announces():
    title = gdce_stats.build_title(2026, 10, {})
    assert title.startswith("Hải quan Campuchia công bố thống kê thương mại tháng 10/2026")
    assert ":" not in title.split("(số tạm tính)")[1]


class _R:
    def __init__(self, status, payload=None, content=b""):
        self.status_code, self._p, self.content = status, payload, content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def json(self):
        return self._p


def test_fetch_items_falls_back_when_download_forbidden():
    def get(url, **kw):
        if "publicationRelease" in url:
            return _R(200, {"data": {"contents": REL}})
        return _R(403)
    items = gdce_stats.fetch_items(get)
    assert len(items) == 1 and "tháng 10/2026" in items[0]["title"] and "tỷ USD" not in items[0]["title"]
    assert items[0]["official"] and items[0]["link"] == gdce_stats.HOME


def test_fetch_items_with_numbers_when_download_ok():
    def get(url, **kw):
        if "publicationRelease" in url:
            return _R(200, {"data": {"contents": REL}})
        return _R(200, content=_xlsx(TOTAL))
    items = gdce_stats.fetch_items(get)
    assert "xuất khẩu 2,90 tỷ USD" in items[0]["title"] and "nhập khẩu 2,90 tỷ USD" in items[0]["title"]
