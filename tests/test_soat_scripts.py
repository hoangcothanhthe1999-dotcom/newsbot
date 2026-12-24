"""Script chuẩn bị soát hằng ngày và chấm điểm nguồn."""
from datetime import datetime

import pytest

from scripts import soat_prep, source_score

END = datetime(2026, 12, 18, 16, 10, tzinfo=soat_prep.VN).timestamp()
A = "Campuchia nhận khoản vay 52 triệu USD từ ADB cho y tế"


def _it(title, hours_ago, **kw):
    return {"title_vi": title, "summary": "", "source": "s", "to": {"1": END - hours_ago * 3600}, **kw}


def test_prep_marks_suspect_from_previous_days_and_feedback():
    state = {"items": {"a": _it(A, 40), "b": _it("ADB cấp khoản vay 52 triệu USD cho y tế Campuchia", 2, fb="dup"),
                       "old": _it(A, 200)}}
    out = soat_prep.lines(state, END)
    assert out[0].startswith("Tổng 1 tin trong khung; 1 tin trong 72h trước")
    assert "nghi P0: " + A in out[1]
    assert "BOSS BẤM TRÙNG" in out[1]


@pytest.mark.parametrize("junk,dup,ok,advice", [
    (6, 2, 4, "xem xét chặn hoặc hạ ưu tiên"),
    (1, 9, 2, "chủ yếu chép lại: xem xét hạ ưu tiên"),
    (1, 3, 8, "giữ"),
    (5, 0, 0, "chưa đủ mẫu"),
])
def test_source_advice(junk, dup, ok, advice):
    rows = ([{"date": "17/12/2026", "kind": "junk", "item": {"source": "x"}}] * junk
            + [{"date": "17/12/2026", "kind": "ok", "item": {"source": "x"}}] * ok
            + [{"date": "17/12/2026", "kind": "dup", "source": "x"}] * dup)
    assert source_score.score(rows)[1][0]["advice"] == advice


def test_source_score_counts_stale_items_written_by_soat_cases():
    """soat_cases.py ghi cả ca `stale` (tin cũ, từ 22/12); bảng điểm phải đếm chứ không dừng vì KeyError."""
    rows = [{"date": "24/12/2026", "kind": k, "item": {"source": "x"}} for k in ("ok", "ok", "ok", "stale")]
    _dates, out = source_score.score(rows)
    assert (out[0]["n"], out[0]["ok"], out[0]["stale"], out[0]["junk_pct"]) == (4, 3, 1, 0)


def test_source_score_prints_stale_column(tmp_path, monkeypatch, capsys):
    path = tmp_path / "cases.jsonl"
    path.write_text('{"date": "24/12/2026", "kind": "stale", "item": {"source": "x"}}\n', encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["source_score.py", str(path)])
    source_score.main()
    assert "| x | 1 | 0 | 1 | 0 (0%) | 0 (0%) | chưa đủ mẫu |" in capsys.readouterr().out


def test_source_score_uses_latest_days_by_calendar():
    rows = [{"date": d, "kind": "ok", "item": {"source": d}} for d in ("30/11/2026", "02/12/2026", "17/12/2026")]
    dates, out = source_score.score(rows, days=2)
    assert dates == ["02/12/2026", "17/12/2026"] and len(out) == 2


def test_frame_end_defaults_to_1610_vn():
    from datetime import datetime
    assert soat_prep.frame_end("18/12/2026") == datetime(2026, 12, 18, 16, 10, tzinfo=soat_prep.VN).timestamp()
    assert soat_prep.frame_end("18/12/2026", "21:00") == datetime(2026, 12, 18, 21, 0, tzinfo=soat_prep.VN).timestamp()
