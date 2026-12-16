"""daily_table/check_run lấy run NewsBot theo workflow newsbot.yml, có phân trang và khoảng created (lỗi 30/11: gọi actions/runs của
mọi workflow, 100 mục đầu, nên ngày/cửa sổ cũ chỉ còn 7/12 run hoặc 0 run)."""
import json
from datetime import datetime, timedelta, timezone

import check_run
import daily_table

VN = timezone(timedelta(hours=7))


class Fake:
    def __init__(self, pages):
        self.pages = pages
        self.urls = []

    def __call__(self, cmd, capture_output=True, check=True):
        url = cmd[2]
        self.urls.append(url)
        page = int(url.rsplit("page=", 1)[1])
        runs = self.pages.get(page, [])

        class R:
            stdout = json.dumps({"workflow_runs": runs}).encode()
        return R()


def _runs(first_id, n, hour):
    return [{"id": first_id + i, "created_at": f"2026-12-01T{hour + i // 60:02d}:{i % 60:02d}:00Z"} for i in range(n)]


def test_phan_trang_va_chi_goi_workflow_newsbot(monkeypatch):
    fake = Fake({1: _runs(1000, 100, 3), 2: _runs(2000, 5, 6)})
    monkeypatch.setattr(check_run.subprocess, "run", fake)
    ids = daily_table.list_window_run_ids("2026-12-01")
    assert len(ids) == 105
    assert ids == sorted(ids)   # theo thứ tự thời gian
    assert len(fake.urls) == 2
    for u in fake.urls:
        assert "/actions/workflows/newsbot.yml/runs?" in u
        assert "status=completed" in u
        assert "created=2026-11-30T09:15:00Z..2026-12-01T09:15:00Z" in u


def test_list_day_run_ids_dung_cua_so_1615_vn(monkeypatch):
    # cùng cửa sổ 16:15 -> 16:15 với daily_table.window (không còn ngày lịch 00:00-24:00 làm sót phiên đêm)
    fake = Fake({1: _runs(1, 3, 2)})
    monkeypatch.setattr(check_run.subprocess, "run", fake)
    assert check_run.list_day_run_ids("2026-12-01") == [1, 2, 3]
    assert "created=2026-11-30T09:15:00Z..2026-12-01T09:15:00Z" in fake.urls[0]


def test_bo_qua_dong_hong_va_trang_rong(monkeypatch):
    bad = [{"id": "x", "created_at": "2026-12-01T01:00:00Z"}, {"id": 7, "created_at": "bad"}, {"id": 8, "created_at": "2026-12-01T01:00:00Z"}]
    monkeypatch.setattr(check_run.subprocess, "run", Fake({1: bad}))
    assert check_run.list_newsbot_runs(datetime(2026, 12, 1, tzinfo=VN), datetime(2026, 12, 2, tzinfo=VN)) == [8]
    monkeypatch.setattr(check_run.subprocess, "run", Fake({}))
    assert check_run.list_newsbot_runs(datetime(2026, 12, 1, tzinfo=VN), datetime(2026, 12, 2, tzinfo=VN)) == []
