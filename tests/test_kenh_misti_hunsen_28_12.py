"""28/12: thêm kênh MISTI, Hun Sen; dịch vụ đọc hộ từ chối thì phải ghi log, không im lặng."""
import logging
from types import SimpleNamespace

import bot
import sources


def test_new_channels_seeded_once_into_existing_state():
    new = {"infomisti", "spmhunsen"}
    rows = {c["u"]: c for c in sources.DEFAULT_CHANNELS}
    assert all(rows[u]["official"] for u in new)
    st = {"meta": {"seeded_ch": [c.lower() for c in rows if c not in new]}, "channels": [{"u": "TheAKP"}]}
    assert set(bot.merge_default_channels(st)) == new
    st["channels"] = [c for c in st["channels"] if c["u"] not in new]      # chủ bot gỡ thì không tự quay lại
    assert bot.merge_default_channels(st) == []


def test_reader_refusal_is_logged(monkeypatch, caplog):
    monkeypatch.setattr(bot, "READER_FALLBACK", True)
    monkeypatch.setattr(bot.HTTP, "get", lambda *a, **k: SimpleNamespace(status_code=401))
    with caplog.at_level(logging.WARNING, logger="newsbot"):
        assert bot._reader_links("https://vi-du.example/tin") == (None, None)
    assert "HTTP 401" in caplog.text
