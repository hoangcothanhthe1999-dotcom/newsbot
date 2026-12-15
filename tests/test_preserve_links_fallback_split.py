"""Tests for #10: preserve source links in parse-entities fallback and >3800 line splitting."""
import importlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FAKE_TOKEN = "123456:FAKE-TOKEN_abcDEF"


@pytest.fixture()
def bot_mod(monkeypatch, tmp_path):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", FAKE_TOKEN)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("ALLOWED_USERS", raising=False)
    sys.path.insert(0, str(ROOT))
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    yield mod
    sys.path.remove(str(ROOT))


def test_parse_entities_fallback_preserves_anchor_link(bot_mod, monkeypatch):
    """Fallback khi Telegram báo 'can't parse entities' vẫn phải giữ nguyên link gốc."""
    sent_payloads = []

    def _fake_tg(method, **params):
        sent_payloads.append(dict(params))
        if len(sent_payloads) == 1:
            bot_mod._last_tg_error[0] = "Bad Request: can't parse entities: Can't find end of the entity"
            return None
        bot_mod._last_tg_error[0] = ""
        return {"message_id": 10}

    monkeypatch.setattr(bot_mod, "tg", _fake_tg)
    html_msg = '<b>Tin kinh tế Campuchia <bad</b>\n\n<a href="https://example.com/cam-news-1">Đọc bài gốc</a>'
    res = bot_mod.send("111", html_msg)

    assert res == {"message_id": 10}
    assert len(sent_payloads) == 2
    assert "parse_mode" not in sent_payloads[1]
    assert "https://example.com/cam-news-1" in sent_payloads[1]["text"]


def test_split_message_over_3800_preserves_anchor_links_and_does_not_cut_url(bot_mod):
    """Cắt dòng >3800 ký tự không được làm mất link gốc hoặc cắt đứt URL giữa chừng."""
    url_mid = "https://example.com/article-at-boundary"
    url_end = "https://example.com/final-source-link"
    long_line = (
        ("A " * 1895)
        + f'<a href="{url_mid}">Nguồn giữa</a> '
        + ("B " * 200)
        + f'<a href="{url_end}">Link gốc</a>'
    )
    assert len(long_line) > 3800

    parts = bot_mod.split_message(long_line, limit=3800)
    assert len(parts) >= 2
    assert all(len(p) <= 3800 for p in parts)
    joined = "\n".join(parts)
    assert url_mid in joined
    assert url_end in joined
    # Không để sót thẻ HTML cụt giữa các phần
    assert "<a " not in joined and "</a>" not in joined
