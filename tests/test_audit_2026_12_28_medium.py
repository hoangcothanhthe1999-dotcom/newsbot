"""Regression tests for 2026-12-28 audit verified medium-severity bugs."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

import daily_alert
import economic_intelligence
import filter_rules
from scripts import openrouter_review


def test_m3_sanctioned_does_not_match_sanction_exception():
    """M3: 'sanctioned' (approved) must not trigger the 'sanction' foreign-only keep exception."""
    it = {
        "title": "Local council sanctioned a new public park event",
        "desc": "Officials approved the weekend festival in Europe.",
        "link": "https://example.org/international/local-park-event",
        "source": "Example News",
        "domain": "example.org",
    }
    assert filter_rules.is_foreign_only_without_cambodia_anchor(it) is True


def test_m5_daily_alert_reports_check_run_nonzero_exit(monkeypatch, tmp_path):
    """M5: if check_run.py exits non-zero, daily_alert must treat it as abnormal and alert."""
    fake_state = tmp_path / "state.json"
    fake_state.write_text('{"owner": 123456, "chats": {}}', encoding="utf-8")
    monkeypatch.setenv("NEWSBOT_STATE_PATH", str(fake_state))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "dummy-token")
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "123456")

    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 1, stdout="ok looking line\n", stderr="Traceback: boom\n")

    sent = []
    monkeypatch.setattr(daily_alert.subprocess, "run", fake_run)
    monkeypatch.setattr(daily_alert, "quality_report", lambda day: "Chất lượng tin: ổn")
    monkeypatch.setattr(daily_alert, "send_telegram", lambda tok, cid, text: sent.append(text))

    assert daily_alert.main() == 0
    assert sent, "daily_alert must send an alert when check_run.py exits non-zero"
    assert "check_run.py" in sent[0]


def test_m6_contains_secret_encrypted_key_and_linear_speed():
    """M6: detect ENCRYPTED PRIVATE KEY and avoid slow regex scanning on long lines."""
    assert openrouter_review.contains_secret("-----BEGIN ENCRYPTED PRIVATE KEY-----") is True
    assert openrouter_review.contains_secret("-----BEGIN DSA PRIVATE KEY-----") is True
    assert openrouter_review.contains_secret("-----BEGIN PGP PRIVATE KEY BLOCK-----") is True

    # Telethon StringSession starting with 1 and containing base64 url-safe chars
    fake_session = "1" + ("AbCdEfGh1234567890_-" * 18) + "="
    assert openrouter_review.contains_secret(fake_session) is True

    # Speed guard on long adversarial line (should finish well under 0.5s)
    long_line = "a" * 50_000 + " token=" + "x" * 200
    t0 = time.perf_counter()
    openrouter_review.contains_secret(long_line)
    assert time.perf_counter() - t0 < 0.5


def test_m7_weekly_recall_does_not_dump_private_report_to_public_summary():
    """M7: weekly-recall.yml must not cat private repo report into public GITHUB_STEP_SUMMARY."""
    wf = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "weekly-recall.yml"
    content = wf.read_text(encoding="utf-8")
    assert 'cat ".newsbot-state/${OUT}" >> "$GITHUB_STEP_SUMMARY"' not in content


def test_m8_nbc_news_and_us_cdc_not_cambodian_economic_agencies():
    """M8: 'NBC News' and US 'CDC' must not be identified as Cambodia NBC/CDC."""
    nbc_news_item = {
        "title": "NBC News reports on US inflation outlook",
        "desc": "Economy update from Washington.",
        "source": "NBC News",
        "domain": "nbcnews.com",
        "link": "https://www.nbcnews.com/business/economy",
    }
    us_cdc_item = {
        "title": "US CDC issues new travel guidance",
        "desc": "Centers for Disease Control health notice for Cambodia travelers.",
        "source": "CDC",
        "domain": "cdc.gov",
        "link": "https://www.cdc.gov/travel/cambodia",
    }
    assert economic_intelligence.identify_agency(nbc_news_item) == "OTHER"
    assert economic_intelligence.identify_agency(us_cdc_item) == "OTHER"
    assert filter_rules.is_priority_economic_item(us_cdc_item) is False
    assert filter_rules.is_priority_economic_item(
        {
            "title": "Cambodia update from NBC News",
            "desc": "Feature report on Cambodia.",
            "source": "NBC News",
            "domain": "nbcnews.com",
            "link": "https://www.nbcnews.com/world/cambodia",
        }
    ) is False


def test_m4_ai_summary_null_does_not_become_none_string():
    """M4: bot.py summary parsing must coerce JSON null to '' instead of 'None'."""
    bot_src = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    assert '"summary": str(d.get("summary", "")).strip(),' not in bot_src
