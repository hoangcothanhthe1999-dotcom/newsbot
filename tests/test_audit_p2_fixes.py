"""Hồi quy kiểm toán 08/12 P2: hàng đợi hết hạn, validator state sâu."""
import json

import pytest

import bot
from scripts.validate_private_state import StateValidationError, validate_state


def _rec(i, queued_at):
    return {"item": {"id": i, "title": "t", "ts": queued_at}, "tags": ["x"], "queued_at": queued_at}


def test_pending_entries_expires_old_queue(monkeypatch):
    monkeypatch.setattr(bot, "trace", lambda *a, **k: None)
    now = 1_000_000.0
    cs = {"sent": {}, "pending": {"old": _rec("old", now - 30 * 3600), "new": _rec("new", now - 5 * 3600)}}
    got = bot.pending_entries(cs, now)
    assert [it["id"] for it, _t in got] == ["new"]
    assert "old" not in cs["pending"] and "old" in cs["sent"]


def _write(tmp_path, **over):
    st = {"offset": 1, "owner": None, "chats": {}, "items": {}, "meta": {}, "channels": []}
    st.update(over)
    p = tmp_path / "state.json"
    p.write_text(json.dumps(st), encoding="utf-8")
    return p


@pytest.mark.parametrize("over", [
    {"offset": 1.5},
    {"chats": {"123": None}},
    {"chats": {"123": {"sent": []}}},
    {"chats": {"123": {"titles": {}}}},
    {"items": {"a": None}},
])
def test_validator_rejects_bad_inner_structure(tmp_path, over):
    with pytest.raises(StateValidationError):
        validate_state(_write(tmp_path, **over))


def test_validator_accepts_good_state(tmp_path):
    validate_state(_write(tmp_path, offset=5.0, chats={"1": {"sent": {}, "titles": [], "topics": []}}, items={"a": {}}))
