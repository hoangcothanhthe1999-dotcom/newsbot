"""22/12: phép đo hằng ngày phải tự thấy tin cũ, trùng link, trùng sự kiện, kể cả tin gửi qua hàng sáng."""
import json
from datetime import date, datetime

import pytest

import check_run
import daily_alert
import event_age
import quality_metrics as qm

DAY = "2026-12-22"
START, END = qm.window(DAY)
AT = datetime(2026, 12, 22, 15, 39, tzinfo=qm.VN).timestamp()


def _item(i, at=AT, summary="Vào ngày 22/12/2026 tại Phnôm Pênh, hai bên ký thỏa thuận.", link=None, ev=None):
    return {"id": str(i), "title_vi": f"Tin {i}", "summary": summary, "link": link or f"https://x.kh/{i}",
            "to": {"1": at}, "ev": {"1": ev} if ev else {}}


def _state(*items):
    return {"items": {i["id"]: i for i in items}}


@pytest.mark.parametrize("summary,expected", [
    ("Vào ngày 25/7, Quân đội Hoàng gia Thái Lan sơ tán hơn 60.000 người.", date(2026, 7, 25)),
    ("Vào lúc 18h10 ngày 23/8, tại tỉnh Ubon Ratchathani, Thủ tướng Thái Lan...", date(2026, 8, 23)),
    ("Vào chiều ngày 14 tháng 12 năm 2026, Quốc vụ khanh...", date(2026, 12, 14)),
    ("Ngày 1/1, luật mới có hiệu lực.", date(2027, 1, 1)),
    ("Quân đội Campuchia bác bỏ cáo buộc về vụ nổ ngày 8/12/2026.", None),
    ("Vào ngày 31/2/2026, tại...", None),
    ("", None),
])
def test_summary_lead_date(summary, expected):
    assert event_age.summary_lead_date(summary, date(2026, 12, 22)) == expected


def test_counts_each_failure_kind():
    old = _item(1, summary="Vào ngày 19/05/2026, Bộ Môi trường ra thông cáo.")
    same = _item(2, ev={"v": "same", "of": "1"})
    first = _item(3, at=START - 3600, link="https://x.kh/a?utm_source=t")
    again = _item(4, link="https://x.kh/a")
    blind = _item(5, summary="")
    m = qm.measure(_state(old, same, first, again, blind), START, END)
    assert (m["sent"], len(m["stale"]), len(m["dup_event"]), len(m["dup_link"]), m["no_summary"]) == (4, 1, 1, 1, 1)
    assert sum(ln.startswith("🔴") for ln in qm.report_lines(m)) == 3


def test_yesterday_event_is_not_stale_and_clean_day_has_no_alarm():
    m = qm.measure(_state(_item(1, summary="Vào ngày 21/12/2026, Thủ tướng gặp...")), START, END)
    assert not any(ln.startswith("🔴") for ln in qm.report_lines(m))


def test_daily_alert_surfaces_stale(tmp_path, monkeypatch):
    p = tmp_path / "state.json"
    p.write_text(json.dumps(_state(_item(1, summary="Vào ngày 25/7, quân đội sơ tán dân."))), encoding="utf-8")
    monkeypatch.setenv("NEWSBOT_STATE_PATH", str(p))
    msg = daily_alert.build_alert("📅 2 phiên; gửi 1 tin\n" + daily_alert.quality_report(DAY))
    assert msg and "CŨ" in msg


def test_unreadable_state_is_an_alarm(tmp_path, monkeypatch):
    monkeypatch.setenv("NEWSBOT_STATE_PATH", str(tmp_path / "khong_co.json"))
    assert daily_alert.quality_report(DAY).startswith("🔴")


def test_check_run_sees_duplicates_from_every_send_route():
    line = "LEDGER|abc12345|Báo A|send|sent|sent_morning_queue|Tiêu đề"
    assert any("Gửi trùng" in x for x in check_run.analyse(f"{line}\n{line}\nRUNSUM {{\"sent\": 2}}"))


def test_link_key_keeps_article_ids_but_drops_tracking():
    assert qm.link_key("https://youtube.com/watch?v=a") != qm.link_key("https://youtube.com/watch?v=b")
    assert qm.link_key("https://X.kh/a/?utm_source=t&fbclid=1") == qm.link_key("http://x.kh/a")
