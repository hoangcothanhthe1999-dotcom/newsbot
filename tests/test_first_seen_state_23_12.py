"""store_item phải lưu mốc bot THẤY tin lần đầu (discovered_at) để soát đo độ trễ nguồn bằng state, không phải grep log."""
import importlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _bot(monkeypatch, tmp_path):
    sys.path.insert(0, ROOT)
    sys.modules.pop("bot", None)
    mod = importlib.import_module("bot")
    monkeypatch.setattr(mod, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(mod, "save_state", lambda: None)
    mod.STATE["items"] = {}
    return mod


def _item(**kw):
    it = {"id": "a1", "title": "T", "link": "https://x.test/a", "source": "S", "ts": 1000.0, "desc": "d"}
    it.update(kw)
    return it


def test_store_item_keeps_discovered_at(monkeypatch, tmp_path):
    mod = _bot(monkeypatch, tmp_path)
    mod.store_item(_item(discovered_at=2000.0, first_discovered_at=1500), cid=1)
    rec = mod.STATE["items"]["a1"]
    assert rec["discovered_at"] == 2000.0 and rec["first_discovered_at"] == 1500


def test_store_item_does_not_lose_earlier_first_seen(monkeypatch, tmp_path):
    mod = _bot(monkeypatch, tmp_path)
    mod.store_item(_item(discovered_at=2000.0, first_discovered_at=1500), cid=1)
    mod.store_item(_item(), cid=2)          # lần lưu sau không mang mốc: không được xóa mốc cũ
    rec = mod.STATE["items"]["a1"]
    assert rec["discovered_at"] == 2000.0 and rec["first_discovered_at"] == 1500
