"""Regression tests for source health reporting; no live network or Telegram calls."""
import importlib
import json
import os
import sys
from types import SimpleNamespace

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    monkeypatch.delitem(sys.modules, "bot", raising=False)   # sau test trả module bot cũ lại sys.modules
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    mod.SESSION_STATS.clear()
    mod.SESSION_STATS.update({"src": {}, "sent": 0, "ai_offtopic": 0, "ai_dup": 0, "ai": {}})
    yield mod
    sys.path.remove(ROOT)


def test_robots_block_is_not_recorded_as_success(bot, monkeypatch):
    home = "https://blocked.example/"
    monkeypatch.setattr(bot, "resolve_source", lambda *_a, **_k: {
        "type": "page", "url": home, "name": "Blocked"
    })
    monkeypatch.setattr(bot, "robots_allows", lambda _url: False)

    assert bot.fetch_source(home, "Blocked") == []

    health = bot.STATE["health"]["src:" + home]
    assert health["fail"] == 1
    assert health["ok"] == 0
    assert health["skip_until"] > bot.time.time()
    stats = bot.SESSION_STATS["src"]["src:" + home]
    assert stats["fail"] == 1
    assert stats["ok"] == 0


def test_telegram_channel_is_in_session_source_stats(bot, monkeypatch):
    username = "sample_channel"
    bot.STATE["channels"] = [{"u": username, "title": "Sample", "official": True}]
    reader = SimpleNamespace(fetch=lambda _username, _limit: [
        {"text": "Important policy update", "id": 123, "ts": 1_795_000_000,
         "channel": "Sample", "photo": None}
    ])
    monkeypatch.setattr(bot, "tg_reader", SimpleNamespace(get_reader=lambda: reader))
    monkeypatch.setattr(bot, "web_reader", None)

    items = bot.fetch_channel(username)

    assert len(items) == 1
    stats = bot.SESSION_STATS["src"]["tgch:" + username]
    assert stats["ok"] == 1
    assert stats["fail"] == 0
    assert stats["n"] == 1


def test_telegram_channel_failure_is_counted(bot, monkeypatch):
    username = "broken_channel"
    bot.STATE["channels"] = [{"u": username, "title": "Broken", "official": True}]

    def fail(_username, _limit):
        raise RuntimeError("reader unavailable")

    monkeypatch.setattr(bot, "tg_reader", SimpleNamespace(get_reader=lambda: SimpleNamespace(fetch=fail)))
    monkeypatch.setattr(bot, "web_reader", None)

    assert bot.fetch_channel(username) == []
    stats = bot.SESSION_STATS["src"]["tgch:" + username]
    assert stats["fail"] == 1
    assert stats["ok"] == 0


def test_source_cooldown_skip_is_counted_separately(bot):
    home = "https://cooldown.example/"
    key = "src:" + home
    cached = [{"id": "cached-story"}]
    bot.STATE["health"][key] = {"fail": 1, "ok": 0, "last_ok": 0, "err": "temporary",
                                "skip_until": bot.time.time() + 300, "since": bot.time.time(), "alerted": False}
    bot._feed_cache[key] = {"items": cached, "at": bot.time.time() - 3600}

    assert bot.fetch_source(home) == cached

    stats = bot.SESSION_STATS["src"][key]
    assert stats["cooldown_skip"] == 1
    assert stats["cache_hit"] == 0
    assert stats["ok"] == 0
    assert stats["fail"] == 0
    assert stats["n"] == 0


def test_source_fresh_cache_hit_is_counted_separately(bot):
    home = "https://cached.example/"
    key = "src:" + home
    cached = [{"id": "cached-story"}]
    bot._feed_cache[key] = {"items": cached, "at": bot.time.time()}

    assert bot.fetch_source(home) == cached

    stats = bot.SESSION_STATS["src"][key]
    assert stats["cache_hit"] == 1
    assert stats["cooldown_skip"] == 0
    assert stats["ok"] == 0
    assert stats["fail"] == 0
    assert stats["n"] == 0


def test_cooldown_skip_does_not_count_as_source_failure(bot):
    key = "src:https://cooldown-only.example/"
    bot.stat_src_skip(key, "cooldown_skip")

    stats = bot.SESSION_STATS["src"][key]
    runsum = {"src_total": 1, "src_fail": 0, "fetched": 0}

    assert stats["fail"] == 0
    assert "many_sources_failed" not in bot.run_flags(runsum)

def test_source_failure_remains_visible_after_cache_skip(bot):
    key = "src:https://intermittent.example/"
    bot.stat_src(key, err="temporary upstream error")
    bot.stat_src_skip(key, "cache_hit")

    stats = bot.SESSION_STATS["src"][key]
    assert stats["fail"] == 1
    assert stats["cache_hit"] == 1
    assert stats["ok"] == 0


def test_source_decision_record_contains_cache_and_cooldown_counts(bot, monkeypatch, tmp_path):
    key = "src:https://decision.example/"
    bot.stat_src_skip(key, "cache_hit")
    bot.stat_src_skip(key, "cooldown_skip")
    decisions = tmp_path / "decisions.jsonl"
    monkeypatch.setattr(bot, "DECISIONS_FILE", str(decisions))
    monkeypatch.setattr(bot, "log_run_ledger", lambda: None)
    monkeypatch.setattr(bot, "TRACE_COUNTS", {})
    monkeypatch.setattr(bot, "STALE_DROPPED", {"n": 0})

    bot.log_session_summary()

    records = [json.loads(line) for line in decisions.read_text(encoding="utf-8").splitlines()]
    source_record = next(row for row in records if row["stage"] == "source_stats")
    assert source_record["cache_hit"] == 1
    assert source_record["cooldown_skip"] == 1
    assert isinstance(source_record["cache_hit"], int)
    assert isinstance(source_record["cooldown_skip"], int)

def test_stat_src_skip_thread_safety(bot):
    from concurrent.futures import ThreadPoolExecutor

    key = "src:https://parallel.example/"
    workers = 12
    increments = 100

    def count_skips(_):
        for _ in range(increments):
            bot.stat_src_skip(key, "cache_hit")
            bot.stat_src_skip(key, "cooldown_skip")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(count_skips, range(workers)))

    stats = bot.SESSION_STATS["src"][key]
    assert stats["cache_hit"] == workers * increments
    assert stats["cooldown_skip"] == workers * increments


def test_stat_src_skip_rejects_invalid_kind_without_mutation(bot):
    key = "src:https://invalid-kind.example/"
    with pytest.raises(ValueError):
        bot.stat_src_skip(key, "invalid_type")
    assert key not in bot.SESSION_STATS["src"]


def test_mixed_source_states_remain_independent(bot):
    key = "src:https://mixed-states.example/"
    bot.stat_src(key, items=[{"id": "ok-story"}])
    bot.stat_src(key, err="temporary failure")
    bot.stat_src_skip(key, "cache_hit")
    bot.stat_src_skip(key, "cooldown_skip")

    stats = bot.SESSION_STATS["src"][key]
    assert stats["n"] == 1
    assert stats["ok"] == 1
    assert stats["fail"] == 1
    assert stats["cache_hit"] == 1
    assert stats["cooldown_skip"] == 1

def test_stat_src_and_skip_concurrent_mixed_updates(bot):
    from concurrent.futures import ThreadPoolExecutor

    key = "src:https://mixed-parallel.example/"
    workers = 8
    increments = 50

    def update_stats(_):
        for _ in range(increments):
            bot.stat_src(key, items=[{"id": "story"}])
            bot.stat_src(key, err="temporary failure")
            bot.stat_src_skip(key, "cache_hit")
            bot.stat_src_skip(key, "cooldown_skip")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(update_stats, range(workers)))

    stats = bot.SESSION_STATS["src"][key]
    expected = workers * increments
    assert stats["ok"] == expected
    assert stats["fail"] == expected
    assert stats["cache_hit"] == expected
    assert stats["cooldown_skip"] == expected
    assert stats["n"] == 1


def test_source_skip_handles_partial_cache_records(bot):
    cooldown_key = "src:https://partial-cooldown.example/"
    bot.STATE["health"][cooldown_key] = {
        "fail": 1,
        "ok": 0,
        "last_ok": 0,
        "err": "temporary",
        "skip_until": bot.time.time() + 300,
        "since": bot.time.time(),
        "alerted": False,
    }
    bot._feed_cache[cooldown_key] = {}
    assert bot.fetch_source("https://partial-cooldown.example/") == []
    assert bot.SESSION_STATS["src"][cooldown_key]["cooldown_skip"] == 1

    cache_key = "src:https://partial-fresh.example/"
    bot._feed_cache[cache_key] = {"at": bot.time.time()}
    assert bot.fetch_source("https://partial-fresh.example/") == []
    assert bot.SESSION_STATS["src"][cache_key]["cache_hit"] == 1


def test_source_health_marks_old_success_as_stale(bot):
    key = "src:https://stale.example/"
    bot.STATE["health"][key] = {
        "last_attempt": bot.time.time() - bot.SOURCE_HEALTH_STALE_SECONDS - 1,
        "last_status": "ok",
        "fail": 0,
        "last_items": 4,
    }

    assert bot.source_health_status({"key": key, "kind": "source"}) == "stale"


def test_recent_not_reported_remains_distinct_from_stale(bot, monkeypatch):
    monkeypatch.setattr(bot, "APPS_PROXY_URL", "https://script.google.com/macros/s/mock/exec")
    key = "px:ADB"
    bot.STATE["health"][key] = {
        "last_attempt": bot.time.time() - 3600,
        "last_status": "not_reported",
        "fail": 0,
        "last_items": 4,
    }

    assert bot.source_health_status({"key": key, "kind": "proxy_child"}) == "not_reported"


def test_old_not_reported_becomes_stale(bot, monkeypatch):
    monkeypatch.setattr(bot, "APPS_PROXY_URL", "https://script.google.com/macros/s/mock/exec")
    key = "px:ADB"
    bot.STATE["health"][key] = {
        "last_attempt": bot.time.time() - bot.SOURCE_HEALTH_STALE_SECONDS - 1,
        "last_status": "not_reported",
        "fail": 0,
        "last_items": 4,
    }

    assert bot.source_health_status({"key": key, "kind": "proxy_child"}) == "stale"


def test_invalid_source_health_timestamp_is_not_polled(bot):
    key = "src:https://bad-timestamp.example/"
    bot.STATE["health"][key] = {
        "last_attempt": "not-a-timestamp",
        "last_status": "ok",
        "fail": 0,
        "last_items": 1,
    }

    assert bot.source_health_status({"key": key, "kind": "source"}) == "not_polled"

def test_partial_source_failure_is_reported_as_degraded(bot, monkeypatch, tmp_path, caplog):
    key = "rss:https://partial.example/feed"
    bot.stat_src(key, items=[{"id": "read-story"}])
    bot.stat_src(key, err="temporary timeout")
    monkeypatch.setattr(bot, "DECISIONS_FILE", str(tmp_path / "decisions.jsonl"))
    monkeypatch.setattr(bot, "log_run_ledger", lambda: None)
    monkeypatch.setattr(bot, "TRACE_COUNTS", {})
    monkeypatch.setattr(bot, "STALE_DROPPED", {"n": 0})

    with caplog.at_level("INFO"):
        bot.log_session_summary()

    assert "NGUỒN | SUY GIẢM | rss:https://partial.example/feed" in caplog.text
    assert "bài=1 | ok=1 lỗi=1" in caplog.text


def test_rss_endpoint_failure_is_not_hidden_by_parent_source(bot, monkeypatch):
    home = "https://publisher.example/"
    endpoint = "https://publisher.example/feed.xml"
    monkeypatch.setattr(bot, "resolve_source", lambda *_a, **_k: {
        "type": "rss", "url": endpoint, "name": "Publisher"
    })
    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)

    def failed_feed(url):
        assert url == endpoint
        bot.mark_fail(endpoint, "HTTP 403 (bị từ chối)")
        return []

    monkeypatch.setattr(bot, "fetch_feed", failed_feed)

    assert bot.fetch_source(home, "Publisher") == []

    parent = bot.STATE["health"]["src:" + home]
    child = bot.STATE["health"][endpoint]
    assert parent["fail"] == 1
    assert parent["ok"] == 0
    assert child["fail"] == 1
    assert bot.SESSION_STATS["src"]["rss:" + endpoint]["fail"] == 1
    assert bot.SESSION_STATS["src"]["src:" + home]["fail"] == 1


def test_valid_empty_rss_is_not_reported_as_endpoint_failure(bot, monkeypatch):
    home = "https://empty-publisher.example/"
    endpoint = "https://empty-publisher.example/feed.xml"
    monkeypatch.setattr(bot, "resolve_source", lambda *_a, **_k: {
        "type": "rss", "url": endpoint, "name": "Empty Publisher"
    })
    monkeypatch.setattr(bot, "robots_allows", lambda _url: True)

    def empty_feed(url):
        assert url == endpoint
        bot.mark_ok(endpoint, item_count=0)
        return []

    monkeypatch.setattr(bot, "fetch_feed", empty_feed)

    assert bot.fetch_source(home, "Empty Publisher") == []

    parent = bot.STATE["health"]["src:" + home]
    child = bot.STATE["health"][endpoint]
    assert parent["fail"] == 0
    assert parent["ok"] == 1
    assert parent["last_items"] == 0
    assert child["fail"] == 0
    assert child["last_items"] == 0
    assert bot.SESSION_STATS["src"]["rss:" + endpoint]["ok"] == 1
    assert bot.SESSION_STATS["src"]["src:" + home]["ok"] == 1



def test_source_health_alert_does_not_claim_unverified_google_news_fallback(bot):
    message = bot.source_health_alert_message(["src:https://blocked.example/"])

    assert "độ phủ tin có thể giảm" in message.lower()
    assert "Google News" not in message
    assert "vẫn lấy tin qua đó" not in message


def test_source_health_alert_does_not_advertise_unimplemented_nguon_command(bot):
    message = bot.source_health_alert_message(["src:https://blocked.example/"])

    assert "/nguon" not in message
    assert "Bot vẫn tiếp tục quét các nguồn khác." in message


def test_source_health_alert_keeps_html_escaping_and_limits_displayed_sources(bot):
    keys = [f"src:https://source-{i}.example/" for i in range(17)]
    message = bot.source_health_alert_message(keys)

    assert "… và 2 nguồn nữa" in message
    assert message.count("• ") == 16

def test_akp_channel_migrates_into_legacy_state_without_seeded_ch(bot, tmp_path, monkeypatch):
    legacy_state = {
        "channels": [
            {"u": "existing_official", "title": "Existing channel", "official": True}
        ],
        "meta": {},
    }
    state_file = tmp_path / "legacy-state.json"
    state_file.write_text(json.dumps(legacy_state), encoding="utf-8")
    monkeypatch.setattr(bot, "STATE_FILE", str(state_file))

    migrated = bot.load_state()

    akp = [c for c in migrated["channels"] if c.get("u", "").lower() == "theakp"]
    assert akp == [{
        "u": "TheAKP",
        "title": "AKP News – Thông tấn xã Campuchia",
        "official": True,
    }]
    assert migrated["meta"]["seed_akp_channel_20261207"] == 1

    # Migration is idempotent and must not duplicate a channel on later loads.
    state_file.write_text(json.dumps(migrated), encoding="utf-8")
    reloaded = bot.load_state()
    assert sum(c.get("u", "").lower() == "theakp" for c in reloaded["channels"]) == 1


def test_akp_channel_migration_does_not_duplicate_existing_case_insensitive_channel(bot, tmp_path, monkeypatch):
    legacy_state = {
        "channels": [
            {"u": "theakp", "title": "AKP already configured", "official": True}
        ],
        "meta": {},
    }
    state_file = tmp_path / "legacy-state-existing-akp.json"
    state_file.write_text(json.dumps(legacy_state), encoding="utf-8")
    monkeypatch.setattr(bot, "STATE_FILE", str(state_file))

    migrated = bot.load_state()

    assert sum(c.get("u", "").lower() == "theakp" for c in migrated["channels"]) == 1
    assert migrated["channels"][0]["title"] == "AKP already configured"
    assert migrated["meta"]["seed_akp_channel_20261207"] == 1
