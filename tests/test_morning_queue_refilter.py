import importlib
import os
import sys
from datetime import datetime

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    monkeypatch.setattr(mod, "item_info", lambda item: {"title_vi": item.get("title_vi", "")})
    def translate_for_test(items):
        for item in items:
            item["title_vi"] = "Tiêu đề " + item["id"]
        return {item["id"] for item in items}
    monkeypatch.setattr(mod, "translate_titles", translate_for_test)
    monkeypatch.setattr(mod, "is_border_news", lambda _i: False)
    monkeypatch.setattr(mod, "item_tier", lambda _i: 2)
    monkeypatch.setattr(mod, "annotate_events", lambda _l: None)
    monkeypatch.setattr(mod, "store_item", lambda *a, **k: None)
    yield mod
    sys.path.remove(ROOT)


def item(bot, item_id):
    ts = datetime(2026, 12, 8, 23, 30, tzinfo=bot.VN_TZ).timestamp()
    return {"id": item_id, "title": f"t {item_id}", "link": "https://e.com/" + item_id,
            "real_link": "https://e.com/" + item_id, "source": "S", "ts": ts, "desc": "d"}


def run(bot, monkeypatch, decisions):
    """decisions: id -> 'keep' | 'drop' | 'hold' | 'lowconf'."""
    sent = []
    monkeypatch.setattr(bot, "send", lambda to, msg, silent=False: sent.append(msg) or True)

    def fake_drop(entries, review_candidates=None):
        kept, dropped = [], []
        for it, tags in entries:
            d = decisions[it["id"]]
            if d == "keep":
                kept.append((it, tags))
            else:
                dropped.append(it)
                if d in ("hold", "lowconf") and review_candidates is not None:
                    review_candidates.append((it, set(tags), d == "lowconf"))
        return kept, dropped

    monkeypatch.setattr(bot, "drop_irrelevant", fake_drop)
    now = datetime(2026, 12, 9, 6, 5, tzinfo=bot.VN_TZ).timestamp()
    cs = {"sent": {}, "pending": {}, "titles": [], "events": []}
    entries = [(item(bot, i), {"campuchia"}) for i in decisions]
    bot.queue_deferred_entries(cs, entries, now - 3600)
    bot.deliver_deferred(1, cs, bot.pending_entries(cs), now)
    return cs, sent


def test_release_refilters_and_blocks_irrelevant_items(bot, monkeypatch):
    cs, sent = run(bot, monkeypatch, {"ok": "keep", "ceremony": "drop"})
    text = "\n".join(sent)
    assert "Tiêu đề ok" in text and "Tiêu đề ceremony" not in text
    assert cs["pending"] == {}
    assert "ceremony" in cs["sent"] and "ok" in cs["sent"]


def test_unrated_items_are_held_for_ai_not_sent(bot, monkeypatch):
    cs, sent = run(bot, monkeypatch, {"unknown": "hold"})
    assert sent == []
    assert cs["pending"] == {}
    assert "unknown" in cs["ai_review"]
    assert "unknown" not in cs["sent"]


def test_review_signal_is_held_when_ai_unavailable(bot, monkeypatch):
    monkeypatch.setattr(bot, "tag_criterion", lambda t: "crit")
    monkeypatch.setattr(bot, "is_calendar_only_title", lambda it: False)
    monkeypatch.setattr(bot, "strong_match", lambda t, it: False)
    monkeypatch.setattr(bot, "hard_official", lambda it: False)
    monkeypatch.setattr(bot, "pre_decide", lambda t, it: None)
    monkeypatch.setattr(bot, "strict_ok", lambda t, it: False)
    monkeypatch.setattr(bot, "fallback_decision", lambda it: "REVIEW")
    monkeypatch.setattr(bot, "ai_relevant", lambda pairs: (set(), {(it["id"], c) for it, c in pairs}))
    it = item(bot, "arakan")
    held = []
    kept, dropped = bot.drop_irrelevant([(it, {bot.CAMBO_TAG})], held)
    assert kept == [] and dropped == [it]
    assert [h[0]["id"] for h in held] == ["arakan"]


def test_image_only_items_are_dropped_before_ai(bot):
    """09/12: tin MISTI 'Image 16: ...' (link .jpg) không được gửi như tin."""
    it = {"id": "img", "title": "Image 16: សភាពាណិជ្ជកម្មអឺរ៉ុប", "link": "https://cdn.misti.gov.kh/images/tiny/a.jpg",
          "source": "MISTI", "desc": "", "ts": 0}
    assert bot.is_image_only_item(it)
    assert bot.pre_decide(bot.CAMBO_TAG, it) is False
    ok = dict(it, title="Cambodia border talks", link="https://example.com/news/1")
    assert not bot.is_image_only_item(ok)


def test_positive_low_confidence_hold_is_persisted_in_deferred_queue(bot, monkeypatch):
    cs, sent = run(bot, monkeypatch, {"uncertain": "lowconf"})
    assert sent == []
    assert cs["pending"] == {}
    assert cs["ai_review"]["uncertain"]["positive_low_confidence"] is True
    assert "uncertain" not in cs["sent"]
