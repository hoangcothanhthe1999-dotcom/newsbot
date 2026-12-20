"""Nguồn lỗi 18/12: robots.txt 4xx theo RFC 9309, đếm nguồn lỗi theo nhóm, endpoint proxy đã thôi dùng, GDELT trên Actions."""
import importlib
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture()
def bot(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:FAKE-TOKEN_test")
    monkeypatch.setenv("STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GDELT_DISCOVERY", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(ROOT)


class _Resp:
    def __init__(self, status, text=""):
        self.status_code = status
        self.text = text
        self.headers = {}


@pytest.mark.parametrize("status", [400, 405, 406, 418])
def test_robots_4xx_unavailable_means_no_rules(bot, monkeypatch, status):
    monkeypatch.setattr(bot, "_robots", {})
    monkeypatch.setattr(bot, "_robots_reason", {})
    monkeypatch.setattr(bot, "safe_get", lambda *a, **k: _Resp(status))
    assert bot.robots_allows("https://kh.usembassy.gov/news/") is True
    assert bot._robots_reason["kh.usembassy.gov"] == ""


@pytest.mark.parametrize("status", [401, 403, 429, 451, 500, 503])
def test_robots_block_and_server_errors_still_pause(bot, monkeypatch, status):
    monkeypatch.setattr(bot, "_robots", {})
    monkeypatch.setattr(bot, "_robots_reason", {})
    monkeypatch.setattr(bot, "safe_get", lambda *a, **k: _Resp(status))
    assert bot.robots_allows("https://blocked.example/news/") is False
    assert bot.robots_block_message("https://blocked.example/news/") == f"robots.txt không xác minh được (HTTP {status})"


def test_robots_disallow_rules_still_respected(bot, monkeypatch):
    monkeypatch.setattr(bot, "_robots", {})
    monkeypatch.setattr(bot, "_robots_reason", {})
    monkeypatch.setattr(bot, "safe_get", lambda *a, **k: _Resp(200, "User-agent: *\nDisallow: /private/\n"))
    assert bot.robots_allows("https://site.example/news/a") is True
    assert bot.robots_allows("https://site.example/private/a") is False


def test_robots_fetch_uses_longer_read_timeout(bot, monkeypatch):
    seen = {}

    def fake_get(url, **kw):
        seen.update(kw)
        return _Resp(404)

    monkeypatch.setattr(bot, "_robots", {})
    monkeypatch.setattr(bot, "_robots_reason", {})
    monkeypatch.setattr(bot, "safe_get", fake_get)
    bot.robots_allows("https://www.mpwt.gov.kh/")
    assert seen["timeout"] == bot.ROBOTS_TIMEOUT
    assert bot.ROBOTS_TIMEOUT[1] >= 20


def test_source_failure_groups_split_dead_fallback_flaky(bot):
    stats = {
        "src:https://dead.example/": {"n": 0, "ok": 0, "fail": 10},
        "src:https://fallback.example/": {"n": 5, "ok": 0, "fail": 1},
        "rss:https://flaky.example/feed": {"n": 10, "ok": 108, "fail": 1},
        "rss:https://fine.example/feed": {"n": 10, "ok": 110, "fail": 0},
    }
    dead, fallback, flaky = bot.source_failure_groups(stats)
    assert dead == ["src:https://dead.example/"]
    assert fallback == ["src:https://fallback.example/"]
    assert flaky == ["rss:https://flaky.example/feed"]


def test_runsum_counts_only_dead_sources_as_failed(bot, monkeypatch):
    lines = []
    monkeypatch.setattr(bot.log, "info", lambda msg, *a, **k: lines.append(msg % a if a else msg))
    bot.SESSION_STATS["src"] = {
        "src:https://dead.example/": {"n": 0, "ok": 0, "fail": 10, "err": "x"},
        "rss:https://flaky.example/feed": {"n": 10, "ok": 108, "fail": 1, "err": "HTTP 503"},
        "src:https://fallback.example/": {"n": 3, "ok": 0, "fail": 1, "err": "403"},
    }
    bot.log_run_ledger()
    import json
    runsum = json.loads(next(line for line in lines if line.startswith("RUNSUM "))[len("RUNSUM "):])
    assert runsum["src_fail"] == 1
    assert runsum["src_fail_names"] == ["src:https://dead.example/"]
    assert runsum["src_fallback"] == 1
    assert runsum["src_flaky"] == 1


def test_retired_proxy_children_are_ignored(bot, monkeypatch):
    payload = [
        {"source": "Kiripost", "error": "0 items"},
        {"source": "Nation Thailand", "error": "0 items"},
        {"source": "MOD Thailand", "error": "0 items"},
    ]

    class _R:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return payload

    monkeypatch.setattr(bot, "APPS_PROXY_URL", "https://script.google.com/macros/s/x/exec")
    monkeypatch.setattr(bot, "_proxy_fetch", lambda url: _R())
    monkeypatch.setitem(bot.STATE, "health", {})
    monkeypatch.setattr(bot, "_feed_cache", {})
    bot.SESSION_STATS["src"] = {}
    bot.fetch_proxy("px:docho")
    keys = set(bot.SESSION_STATS["src"])
    assert "px:Kiripost" not in keys
    assert "px:Nation Thailand" not in keys
    assert "px:Kiripost" not in bot.STATE["health"]
    assert "px:MOD Thailand" not in keys


def test_gdelt_off_on_github_actions_unless_forced(bot, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert "gdelt:cambodia" not in bot.global_discovery_urls("campuchia")
    monkeypatch.setenv("GDELT_DISCOVERY", "1")
    assert "gdelt:cambodia" in bot.global_discovery_urls("campuchia")
    monkeypatch.delenv("GITHUB_ACTIONS")
    monkeypatch.setenv("GDELT_DISCOVERY", "0")
    assert "gdelt:cambodia" not in bot.global_discovery_urls("campuchia")
    monkeypatch.delenv("GDELT_DISCOVERY")
    assert "gdelt:cambodia" in bot.global_discovery_urls("campuchia")
