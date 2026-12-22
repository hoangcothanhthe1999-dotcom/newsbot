"""5 bản sửa Boss duyệt 17/12: bài cũ không ngày đăng, msn vi-vn, thư chúc mừng qua tag 🔎, soát trùng lần cuối, hỏi AI lần hai."""
import json
from datetime import datetime

import pytest

import ai_pipeline
import bot

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=bot.VN_TZ).timestamp()
CID = "4242"
SEARCH_TAG = "🔎 Campuchia: chính trị – quân sự – ngoại giao – kinh tế"

@pytest.fixture(autouse=True)
def _loi_soat_trung_cu(monkeypatch):
    """Các ca ở tệp này kiểm lối soát trùng cũ, còn giữ làm đường lui khi đặt FINAL_GATE=0."""
    monkeypatch.setenv("FINAL_GATE", "0")


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setitem(bot.STATE, "items", {})
    monkeypatch.setattr(bot, "_summary_cache", {})
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    monkeypatch.setattr(bot, "log_dropped", lambda *a, **k: None)
    monkeypatch.delenv("FINAL_DEDUPE", raising=False)


def _item(item_id, title_vi, summary="", **kw):
    bot._summary_cache[item_id] = {"summary": summary, "title_vi": title_vi}
    return {"id": item_id, "title": title_vi, "title_vi": title_vi, "desc": "", "source": "t",
            "link": f"https://example.com/{item_id}", "ts": NOW, **kw}


def _sent(item_id, title_vi, hours_ago=20, cid=CID):
    bot.STATE["items"][item_id] = {"id": item_id, "title": "orig", "title_vi": title_vi, "summary": "",
                                   "to": {cid: NOW - hours_ago * 3600}}


# 1. bài cũ không có ngày đăng
@pytest.mark.parametrize("basis,published,summary,expected", [
    ("state_first_seen", None, "Vào ngày 18/11/2026 tại Manila, Chủ tịch Quốc hội phát biểu.", True),
    ("discovered", None, "Vào ngày 18/11/2026 tại Manila.", True),
    ("state_first_seen", None, "Vào ngày 16/12/2026, nhắc lại sự kiện 18/11/2026.", False),
    ("state_first_seen", None, "Vào ngày 10/12/2026.", False),
    ("state_first_seen", None, "Không nêu ngày nào.", False),
    ("state_first_seen", None, "Ngày lỗi 45/13/2026.", False),
    ("source", NOW, "Vào ngày 18/11/2026 tại Manila.", False),
])
def test_undated_old_content(basis, published, summary, expected):
    it = _item("a", "Tin", summary, time_basis=basis, published_at=published)
    assert bot._undated_content_is_old(it, NOW) is expected


# 1. bản tiếng Việt trên MSN
@pytest.mark.parametrize("link,expected", [
    ("https://www.msn.com/vi-vn/news/national/x/ar-1", True),
    ("https://msn.com/VI-VN/news/x", True),
    ("https://www.msn.com/en-us/news/x", False),
    ("https://notmsn.com/vi-vn/news/x", False),
    ("https://example.com/?u=https://www.msn.com/vi-vn/", False),
])
def test_vietnamese_edition(link, expected):
    it = {"title": "Cambodia", "desc": "", "link": link}
    assert bot.is_vietnamese_edition(it) is expected
    if expected:
        assert bot.pre_decide(SEARCH_TAG, it) is False


# 2. thư chúc mừng
def test_courtesy_dropped_on_search_tag():
    it = {"title": "គណៈកម្មការទី២ ព្រឹទ្ធសភា ផ្ញើសារអបអរសាទរជូនចំពោះ ថ្នាក់ដឹកនាំ", "desc": "",
          "link": "https://senate.gov.kh/news/120029/", "domain": "senate.gov.kh"}
    assert bot.pre_decide(SEARCH_TAG, it) is False
    assert bot.pre_decide("👁 Thượng viện", it) is not False


def test_substantive_letter_not_dropped():
    it = {"title": "Congratulatory message on border agreement", "desc": "", "link": "https://example.com/1"}
    assert bot.pre_decide(SEARCH_TAG, it) is None


# 4. soát trùng lần cuối
def _ai(monkeypatch, answer):
    calls = []

    def fake(prompt):
        calls.append(prompt)
        return answer if answer is None else json.dumps(answer)

    monkeypatch.setattr(bot, "gemini", fake)
    return calls


def _screen(entries, cs=None):
    return [it["id"] for it, _ in bot._pre_send_screen(CID, {} if cs is None else cs, entries, NOW)]


def test_final_dedupe_drops_confirmed_duplicate(monkeypatch):
    _sent("old", "Hội chợ Thương mại Campuchia lần thứ 19 khai mạc tại Phnôm Pênh")
    calls = _ai(monkeypatch, [{"i": 1, "dup": True, "of": "C1"}])
    cs = {"pending": {"new": {}}, "translation_pending": {"new": {}}}
    it = _item("new", "Khai mạc Hội chợ Thương mại Campuchia lần thứ 19")
    assert _screen([(it, set())], cs) == []
    assert len(calls) == 1
    assert cs["sent"]["new"] == NOW
    assert not cs["pending"] and not cs["translation_pending"]


@pytest.mark.parametrize("answer", [
    [], [{"i": 1, "dup": False}], [{"i": 1, "dup": True}],   # AI lỗi/sai dạng: giữ lại (18/12, test_soat_rac_trung_20261218)
    [{"i": 1, "dup": True, "of": "C9"}], [{"i": 7, "dup": True, "of": "C1"}], [{"i": True, "dup": True, "of": "C1"}],
])
def test_final_dedupe_fails_open(monkeypatch, answer):
    _sent("old", "Hội chợ Thương mại Campuchia lần thứ 19 khai mạc")
    _ai(monkeypatch, answer)
    it = _item("new", "Khai mạc Hội chợ Thương mại Campuchia lần thứ 19")
    assert _screen([(it, set())]) == ["new"]


def test_final_dedupe_keeps_earliest_in_same_batch(monkeypatch):
    calls = _ai(monkeypatch, [{"i": 1, "dup": True, "of": "C1"}])
    a = _item("a", "Campuchia và Ấn Độ rà soát hiệp định đầu tư song phương", ts=NOW - 60)
    b = _item("b", "Campuchia và Ấn Độ thúc đẩy hiệp định đầu tư song phương")
    assert _screen([(b, set()), (a, set())]) == ["a"]
    assert len(calls) == 1


@pytest.mark.parametrize("hours,cid", [(80, CID), (5, "other")])
def test_final_dedupe_ignores_old_or_other_chat(monkeypatch, hours, cid):
    _sent("old", "Hội chợ Thương mại Campuchia lần thứ 19 khai mạc", hours_ago=hours, cid=cid)
    calls = _ai(monkeypatch, [{"i": 1, "dup": True, "of": "C1"}])
    it = _item("new", "Khai mạc Hội chợ Thương mại Campuchia lần thứ 19")
    assert _screen([(it, set())]) == ["new"]
    assert calls == []


def test_final_dedupe_kill_switch(monkeypatch):
    monkeypatch.setenv("FINAL_DEDUPE", "0")
    _sent("old", "Hội chợ Thương mại Campuchia lần thứ 19 khai mạc")
    calls = _ai(monkeypatch, [{"i": 1, "dup": True, "of": "C1"}])
    it = _item("new", "Khai mạc Hội chợ Thương mại Campuchia lần thứ 19")
    assert _screen([(it, set())]) == ["new"]
    assert calls == []


def test_final_dedupe_prompt_protects_new_developments():
    p = ai_pipeline.build_final_dedupe_prompt("TIN 1: x")
    assert "Phân vân thì dup=false" in p and "số liệu" in p


# 5. hỏi AI lần hai
@pytest.mark.parametrize("answer,fallback,expected", [
    ([{"i": 1, "dup": True, "of": "A1"}], False, True),
    ([{"i": 1, "dup": True, "of": "A1"}], True, False),
    ([{"i": 1, "dup": False}], False, False),
    (None, False, False),
])
def test_ai_confirms_duplicate(monkeypatch, answer, fallback, expected):
    _ai(monkeypatch, answer)
    monkeypatch.setattr(bot, "_resolve_ai_attempt_provider", lambda: ("x", fallback, None, None))
    it = {"title": "Thma Da family seeks removal of barriers", "desc": "Family asks"}
    assert bot._ai_confirms_duplicate(it, "គ្រួសារនៅថ្មដា") is expected


@pytest.mark.parametrize("confirmed", [True, False])
def test_implausible_verdict_uses_second_opinion(monkeypatch, confirmed):
    _ai(monkeypatch, [{"i": 1, "dup": True, "of": "A1"}])
    monkeypatch.setattr(bot, "_resolve_ai_attempt_provider", lambda: ("gemini", False, None, None))
    monkeypatch.setattr(bot, "ai_fallback_batch_size", lambda n: n)
    monkeypatch.setattr(bot, "_dedupe_match_plausible", lambda *a, **k: False)
    monkeypatch.setattr(bot, "_ai_confirms_duplicate", lambda *a, **k: confirmed)
    it = {"id": "x", "title": "Tin mới", "desc": "", "source": "s", "link": "https://example.com/x"}
    kept, dropped = bot.ai_dedupe([(it, set())], ["Tin đã gửi"])
    assert (len(kept), len(dropped)) == ((0, 1) if confirmed else (1, 0))


# 3. prompt lọc
def test_relevance_prompt_rejects_soft_content():
    import inspect
    assert "PR, talkshow, bản tin gộp" in inspect.getsource(bot.ai_relevant)
