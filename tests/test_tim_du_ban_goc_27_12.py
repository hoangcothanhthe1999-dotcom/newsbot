"""26/12: 3/8 tin trùng lọt vì bản gốc không nằm trong danh sách tin C đưa cho AI (dữ liệu thật rút gọn)."""
import json
import time

import bot
import event_match
import final_gate as fg
from scripts import eval_final_gate as ev

NOW = time.time()
RBC_OLD = {
    "id": "matichon_rbc", "title": "ทภ.2 ถก RBC ทหารเขมร ย้ำยึดข้อตกลง GBC",
    "title_vi": "Thái Lan - Campuchia thảo luận RBC, nhấn mạnh tuân thủ thỏa thuận GBC, ngăn chặn tin giả",
    "summary": "Tại cửa khẩu quốc tế Chong Sa Ngam, Quân khu 2 của Thái và Quân khu 4 của Campuchia họp không chính thức Ban Thư ký "
               "Ủy ban Biên giới Khu vực (RBC).", "desc": "ทภ.2 ถก RBC ทหารเขมร"}
RBC_NEW = {
    "id": "khmertimes_rbc", "title": "Cambodia, Thailand hold informal talks on ceasefire implementation",
    "title_vi": "Campuchia và Thái Lan tổ chức đàm phán không chính thức về thực thi lệnh ngừng bắn",
    "summary": "Campuchia và Thái Lan đã tổ chức các cuộc đàm phán không chính thức về việc thực thi thỏa thuận ngừng bắn.",
    "desc": "#National Cambodia and Thailand held an informal meeting of their Regional Border Committees (RBC) secretariats yesterday "
            "at the Choam–Sa Ngam International Border Checkpoint. READ HERE: https://example.com/a"}
PM_OLD = {
    "id": "bkkpost_pm", "title": "China, Thailand, Cambodia to discuss peace roadmap",
    "title_vi": "Trung Quốc, Thái Lan và Campuchia thảo luận về lộ trình hòa bình",
    "summary": "Thủ tướng Thái Lan Anutin Charnvirakul cho biết ba nước sẽ bàn khôi phục hòa bình tại Quế Lâm tuần tới.", "desc": ""}
PM_NEW = {
    "id": "rfi_pm", "title": "The Nation៖ លោកអនុទីន រំពឹងថាអាចមានកិច្ចពិភាក្សា", "title_vi": "The Nation: Ông Anutin kỳ vọng có thể có cuộc đàm phán",
    "summary": "Theo tờ The Nation, Thủ tướng Thái Lan bày tỏ kỳ vọng với sự hỗ trợ điều phối.", "desc": ""}


def _fillers():
    """Tin cũ chung nhiều chữ Việt với tin mới, đủ để chiếm hết 8 chỗ của cách tìm hiện tại."""
    return [{"id": f"f{n}", "title": f"filler {n}", "desc": "",
             "title_vi": f"Campuchia và Thái Lan đàm phán không chính thức về thực thi lệnh ngừng bắn, cuộc đàm phán kỳ vọng lần {n}",
             "summary": "Thỏa thuận ngừng bắn, bày tỏ kỳ vọng với sự hỗ trợ điều phối, đàm phán không chính thức."} for n in range(12)]


def _blocks(monkeypatch, old, new, on, old_age_h=14.0):
    sent = [{**old, "ts": NOW - old_age_h * 3600, "to": {"1": NOW - old_age_h * 3600}}]
    sent += [{**f, "ts": NOW - 50 * 3600, "to": {"1": NOW - 50 * 3600}} for f in _fillers()]
    monkeypatch.setitem(bot.STATE, "items", {i["id"]: i for i in sent})
    monkeypatch.setitem(bot.STATE, "final_gate_seen", {})
    monkeypatch.setenv("GATE_EXTRA_REFS", "1" if on else "0")
    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        return json.dumps([{"i": 1, "rel": "yes", "ev": "new", "why": "x"}])

    monkeypatch.setattr(bot, "_gate_ai", ask)
    monkeypatch.setattr(bot, "ai_track", lambda _p, fn, *a, **kw: fn(*a, **kw))
    monkeypatch.setattr(bot, "_count_ai_stage", lambda _s: None)
    assert bot._final_gate_verdicts("1", [({**new, "ts": NOW}, set())], NOW)[new["id"]] == (fg.KEEP, "ok")
    return prompts[0]


def test_original_found_by_names_kept_only_in_the_source_text(monkeypatch):
    assert RBC_OLD["title_vi"] not in _blocks(monkeypatch, RBC_OLD, RBC_NEW, False)      # lỗi 26/12
    assert RBC_OLD["title_vi"] in _blocks(monkeypatch, RBC_OLD, RBC_NEW, True)


def test_original_found_by_thai_pm_within_36_hours_only(monkeypatch):
    assert PM_OLD["title_vi"] not in _blocks(monkeypatch, PM_OLD, PM_NEW, False)
    assert PM_OLD["title_vi"] in _blocks(monkeypatch, PM_OLD, PM_NEW, True)
    assert PM_OLD["title_vi"] not in _blocks(monkeypatch, PM_OLD, PM_NEW, True, old_age_h=40)


def test_extra_refs_only_append_and_never_replace(monkeypatch):
    off, on = _blocks(monkeypatch, RBC_OLD, RBC_NEW, False), _blocks(monkeypatch, RBC_OLD, RBC_NEW, True)
    olds = [line for line in off.splitlines() if line.startswith("   C")]
    news = [line for line in on.splitlines() if line.startswith("   C")]
    assert news[:len(olds)] == olds and 0 < len(news) - len(olds) <= event_match.SOURCE_EXTRA + event_match.KHMER_EXTRA + bot._THAI_PM_EXTRA


def test_channel_boilerplate_and_common_words_do_not_link_unrelated_items():
    a = event_match.source_words(event_match.source_text("Rubber prices", "December 26 #Business Khmer Times READ HERE: https://x.y/abc Join Channel"))
    b = event_match.source_words(event_match.source_text("Port opens", "December 26 #National Khmer Times READ HERE: https://x.y/abc Join Channel"))
    assert not a & b
    assert event_match.source_extra(a, [b], set()) == []


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("GATE_EXTRA_REFS", raising=False)
    assert not bot._gate_extra_refs_on()


def test_2612_case_file_is_valid():
    cases = ev.load(ev.SET_2612)
    others = {c["id"] for p in (ev.PATH, ev.HOLDOUT, ev.SET_2412) for c in ev.load(p)}
    assert not {c["id"] for c in cases} & others
    assert all(len(c["ages_h"]) == len(c["refs"]) + len(c["extra_refs"]) for c in cases)


def test_2912_case_file_is_valid():
    cases = ev.load(ev.SET_2912)
    others = {c["id"] for p in (ev.PATH, ev.HOLDOUT, ev.SET_2412, ev.SET_2612) for c in ev.load(p)}
    assert not {c["id"] for c in cases} & others
    assert all(len(c["ages_h"]) == len(c["refs"]) + len(c["extra_refs"]) for c in cases)
    assert all((c.get("goc") in ("refs", "extra", "không")) == (c["label"] == "trùng") for c in cases)
    assert sum(c.get("goc") == "extra" for c in cases) >= 5      # có ca mà chỉ tin C thêm mới đưa được bản gốc cho AI
