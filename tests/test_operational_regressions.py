"""Focused regressions for state safety, dispatch, and worker lifecycle."""
import importlib
import os
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    monkeypatch.delitem(sys.modules, "bot", raising=False)   # nạp bot mới; sau test trả module cũ lại sys.modules
    mod = importlib.import_module("bot")
    mod._pending_sum.clear()
    mod._in_flight.clear()
    mod._in_flight_titles.clear()
    mod.STOP.clear()
    mod.WAKE.clear()
    yield mod
    sys.path.remove(ROOT)


@pytest.mark.parametrize("payload", ["{broken", "[]", "null", '{"chats": []}', '{"pending_summaries": {}}'])
def test_invalid_state_fails_closed_without_rewrite(bot, tmp_path, payload, monkeypatch):
    path = tmp_path / "state.json"
    path.write_text(payload, encoding="utf-8")
    monkeypatch.setattr(bot, "STATE_FILE", str(path))
    with pytest.raises(RuntimeError):
        bot.load_state()
    assert path.read_text(encoding="utf-8") == payload


def test_atomic_in_flight_claim_is_exclusive_and_released_after_failure(bot):
    cs = {"_id": "c1", "sent": {}, "titles": []}
    item = {"id": "story1", "title": "Cambodia border security announcement"}
    barrier = threading.Barrier(8)

    def claim(_):
        barrier.wait()
        return bot.claim_send(cs, item)

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(claim, range(8)))
    assert sum(results) == 1
    bot.unclaim_send(cs, item)
    assert bot.claim_send(cs, item) is True
    bot.complete_send_claim(cs, item)
    assert bot.claim_send(cs, item) is False


def test_different_item_ids_with_similar_titles_share_in_flight_reservation(bot):
    cs = {"_id": "c1", "sent": {}, "titles": []}
    one = {"id": "story1", "title": "Cambodia border talks resume today"}
    two = {"id": "story2", "title": "Cambodia border talks resume today"}
    assert bot.claim_send(cs, one) is True
    assert bot.claim_send(cs, two) is False
    bot.release_send_claim(cs, one)
    assert bot.claim_send(cs, two) is True
    bot.release_send_claim(cs, two)


def test_revalidation_drops_pause_revocation_and_stale_subscription_tags(bot):
    cid = "42"
    live = bot.chat_state(cid)
    live.update(topics=["campuchia"], watch_topics=["vukhi"], keywords=[], paused=True)
    item = {"id": "i1", "title": "Headline", "ts": 10}
    snapshot = {"topics": ["campuchia"], "watch_topics": ["vukhi"], "keywords": [], "scope": {"vn": True, "intl": True}}
    current, out = bot.revalidate_dispatch(cid, snapshot, [(item, {"old-tag"})], {}, 10)
    assert current is None and out == []

    live["paused"] = False
    live["revoked"] = True
    current, out = bot.revalidate_dispatch(cid, snapshot, [(item, {"old-tag"})], {}, 10)
    assert current is None and out == []

    live["revoked"] = False
    current, out = bot.revalidate_dispatch(cid, snapshot, [(item, {"old-tag"})], {}, 10)
    assert current is not None and out == []


def test_watch_topics_are_in_live_topic_set_and_changed_watch_filters_old_tags(bot, monkeypatch):
    cid = "43"
    live = bot.chat_state(cid)
    live.update(topics=[], watch_topics=["campuchia"], keywords=[], paused=False)
    monkeypatch.setattr(bot, "chat_subs", lambda c, _f, _n: [("t:campuchia", "Campuchia", [])]
                        if "campuchia" in bot.eff_topics(c) else [])
    item = {"id": "i2", "title": "Headline", "ts": 10}
    snapshot = {"topics": [], "watch_topics": ["campuchia"], "keywords": [], "scope": {}}
    current, out = bot.revalidate_dispatch(cid, snapshot, [(item, {"Campuchia"})], {}, 10)
    assert current["watch_topics"] == ["campuchia"]
    assert out == [(item, {"Campuchia"})]
    live["watch_topics"] = []
    current, out = bot.revalidate_dispatch(cid, snapshot, [(item, {"Campuchia"})], {}, 10)
    assert out == []


def test_live_revalidation_uses_real_chat_subscriptions_for_watch_topic(bot, monkeypatch):
    cid = "45"
    live = bot.chat_state(cid)
    live.update(topics=[], watch_topics=["vukhi"], keywords=[], paused=False,
                scope={"vn": True, "intl": True})
    item = {"id": "i4", "title": "Headline", "ts": 10, "vn": True}
    monkeypatch.setattr(bot, "collect_topic", lambda topic, *_a, **_k: [item] if topic == "vukhi" else [])
    monkeypatch.setattr(bot, "scope_ok", lambda *_a, **_k: True)
    watch_tag = bot.TOPICS["vukhi"]["name"]
    current, out = bot.revalidate_dispatch(
        cid, {"topics": [], "watch_topics": ["vukhi"], "keywords": [], "scope": live["scope"]},
        [(item, {watch_tag})], {}, 10)
    assert current is not None
    assert out == [(item, {watch_tag})]

    live["watch_topics"] = []
    _current, out = bot.revalidate_dispatch(cid, current, [(item, {watch_tag})], {}, 10)
    assert out == []


def test_changed_topic_config_filters_old_tags(bot, monkeypatch):
    cid = "44"
    live = bot.chat_state(cid)
    live.update(topics=["new_topic"], watch_topics=[], keywords=[], paused=False)
    monkeypatch.setattr(bot, "chat_subs", lambda c, _f, _n: [("t:new_topic", "New topic", [])]
                        if "new_topic" in c["topics"] else [])
    item = {"id": "i3", "title": "Headline", "ts": 10}
    snapshot = {"topics": ["old_topic"], "watch_topics": [], "keywords": [], "scope": {}}
    current, out = bot.revalidate_dispatch(cid, snapshot, [(item, {"Old topic"})], {}, 10)
    assert current["topics"] == ["new_topic"]
    assert out == []


def test_pending_summaries_survive_state_serialization_and_reload(bot, tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    monkeypatch.setattr(bot, "STATE_FILE", str(path))
    monkeypatch.setitem(bot.STATE, "pending_summaries", [])
    monkeypatch.setattr(bot, "_pending_sum", bot.STATE["pending_summaries"])
    item = {"id": "story", "title": "Headline"}
    bot.queue_summary(10, 20, item, {"topic"})
    restored = bot.load_state()
    assert restored["pending_summaries"][0]["mid"] == 20
    assert restored["pending_summaries"][0]["tags"] == ["topic"]


def test_pending_summary_retries_edit_failure_and_saves_removal_on_success(bot, monkeypatch, tmp_path):
    monkeypatch.setattr(bot, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setitem(bot.STATE, "pending_summaries", [])
    monkeypatch.setattr(bot, "_pending_sum", bot.STATE["pending_summaries"])
    monkeypatch.setattr(bot, "GEMINI_KEY", "")  # fallback summarizer remains eligible even without Gemini key
    monkeypatch.setattr(bot, "ai_available", lambda: True)
    item = {"id": "story-edit", "title": "Headline"}
    bot.queue_summary(10, 20, item, {"topic"})
    monkeypatch.setattr(bot, "summarize", lambda items: bot._summary_cache.update({"story-edit": {"summary": "done"}}))
    monkeypatch.setattr(bot, "fmt_item", lambda *_a, **_k: "formatted")
    monkeypatch.setattr(bot, "item_kb", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "store_item", lambda *_a, **_k: None)
    responses = iter([None, {"message_id": 20}])
    monkeypatch.setattr(bot, "edit", lambda *_a, **_k: next(responses))

    bot.process_pending_summaries()
    assert len(bot._pending_sum) == 1
    assert bot._pending_sum[0]["tries"] == 1
    bot.process_pending_summaries()
    assert bot._pending_sum == []
    assert bot.load_state()["pending_summaries"] == []


def test_source_alert_flag_changes_only_after_success(bot, monkeypatch):
    url = "src:https://source.example/"
    monkeypatch.setitem(bot.STATE, "owner", "1")
    monkeypatch.setitem(bot.STATE, "health", {url: {"fail": 4, "since": bot.time.time() - 4 * 3600}})
    monkeypatch.setattr(bot, "send", lambda *_a, **_k: None)
    bot.check_alerts()
    assert "alerted" not in bot.STATE["health"][url]
    monkeypatch.setattr(bot, "send", lambda *_a, **_k: {"message_id": 8})
    bot.check_alerts()
    assert bot.STATE["health"][url]["alerted"] is True
    assert bot.load_state()["health"][url]["alerted"] is True


def test_ai_alert_notification_flag_changes_only_after_success(bot, monkeypatch):
    monkeypatch.setitem(bot.STATE, "owner", "1")
    for key, value in {"ok": False, "status": "API key missing", "notified": False}.items():
        monkeypatch.setitem(bot.AI, key, value)
    monkeypatch.setattr(bot, "send", lambda *_a, **_k: None)
    bot.check_alerts()
    assert bot.AI["notified"] is False
    monkeypatch.setattr(bot, "send", lambda *_a, **_k: {"message_id": 9})
    bot.check_alerts()
    assert bot.AI["notified"] is True
    assert bot.load_state()["ai_alerted_status"] == "API key missing"


def test_worker_shutdown_waits_for_thread_before_return(bot):
    entered, release = threading.Event(), threading.Event()

    def active_worker():
        entered.set()
        release.wait()

    thread = threading.Thread(target=active_worker)
    thread.start()
    assert entered.wait(2)
    done = threading.Event()
    stopper = threading.Thread(target=lambda: (bot.stop_worker(thread), done.set()))
    stopper.start()
    assert not done.wait(0.05)
    release.set()
    assert done.wait(2)
    stopper.join()
    assert not thread.is_alive()


def test_worker_shutdown_timeout_is_bounded_and_reports_not_stopped(bot):
    release = threading.Event()
    thread = threading.Thread(target=release.wait)
    thread.start()
    assert bot.stop_worker(thread, timeout=0.01) is False
    release.set()
    thread.join(2)
    assert not thread.is_alive()


def test_delivery_counts_only_successes_and_sends_split_groups_independently(bot, monkeypatch, caplog):
    monkeypatch.setattr(bot, "MAX_PER_CYCLE", 1)
    monkeypatch.setitem(bot.SESSION_STATS, "sent", 0)
    cs = {"_id": "c1", "titles": [], "sent": {}}
    monkeypatch.setattr(bot, "is_night_item", lambda _it: False)
    monkeypatch.setattr(bot, "prio_key", lambda it, _c: (it["id"],))
    monkeypatch.setattr(bot, "fmt_item", lambda it, *_a: it["id"] + "x" * 2100)
    monkeypatch.setattr(bot, "item_kb", lambda *_a: None)
    monkeypatch.setattr(bot, "store_item", lambda *_a, **_k: None)
    monkeypatch.setattr(bot, "translate_titles", lambda batch: {str(it["id"]) for it in batch})
    monkeypatch.setattr(bot, "should_ring", lambda *_a: False)
    monkeypatch.setattr(bot.time, "sleep", lambda *_a: None)
    responses = iter([{"message_id": 1}, None, {"message_id": 3}])
    monkeypatch.setattr(bot, "send", lambda *_a, **_k: next(responses))
    items = [({"id": f"i{n}", "title": f"Story {n}", "link": f"https://x/{n}", "source": "X", "ts": 10}, {"tag"})
             for n in range(3)]

    with caplog.at_level("INFO"):
        bot.deliver("c1", cs, {"summary": False}, items, 10)
    assert bot.SESSION_STATS["sent"] == 2
    assert len(cs["titles"]) == 2
    assert cs["sent"].keys() == {"i0", "i2"}
    assert "Đã gửi 2 tin cho chat c1" in caplog.text
    assert not bot._in_flight
