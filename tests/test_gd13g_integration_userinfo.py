"""PR219 GD13-G: tích hợp XUYÊN giai đoạn GD11 (Shadow Hook) + GD13-A (original_url) + GD13-C/D/E/F (state, decisions, log).

Mức bằng chứng: ``bot.run_cycle`` THẬT, ``shadow_observe`` THẬT, adapter THẬT, SQLite THẬT, ``save_state`` THẬT; chỉ mạng, AI,
Telegram và ``sleep`` được thay. Dữ liệu GIẢ LẬP (`fakeuser:FakePassG...`). Không dùng state/DB/secret production.
"""
from __future__ import annotations

import sqlite3
from typing import Any

import pytest
from test_event_store_shadow_run_cycle import Run, make_item, shadow

PW = "FakePassG7"
USER = "fakeuser"
SECRETS = (PW, f"{USER}:{PW}")
DIRTY = {
    0: f"https://{USER}:{PW}@news0.example/a/0",                 # userinfo thông thường
    1: f"https://{USER}:{PW}@news1.example:8443/a/1?x=1",        # kèm cổng và query
    2: f"https://{USER}:p@{PW}@news2.example/a/2",               # mật khẩu chứa '@'
}
CLEAN = {i: "https://" + link.split("@")[-1] for i, link in DIRTY.items()}


class DirtyRun(Run):
    def __init__(self, *a: Any, links: dict[int, str], **k: Any):
        self.links = links
        super().__init__(*a, **k)

    def _feed(self) -> list[dict[str, Any]]:
        return [make_item(i, self.now, self.links.get(i)) for i in sorted({i for ids in self.items.values() for i in ids})]


def _dump_db(db) -> str:
    con = sqlite3.connect(db)
    try:
        return "\n".join(con.iterdump())
    finally:
        con.close()


def _article_ids(db) -> list[str]:
    con = sqlite3.connect(db)
    try:
        return sorted(r[0] for r in con.execute("SELECT article_id FROM article"))
    finally:
        con.close()


@pytest.fixture(autouse=True)
def _clean_adapter(monkeypatch):
    monkeypatch.delenv("NEWSBOT_EVENT_STORE_SHADOW_DB", raising=False)
    shadow().reset_totals()
    yield
    shadow().close_all()
    shadow().reset_totals()


@pytest.fixture()
def dirty_cycle(tmp_path, monkeypatch, caplog):
    db = tmp_path / "shadow.db"
    run = DirtyRun(tmp_path / "dirty", monkeypatch, db=str(db), links=DIRTY, items={"1": [0, 1, 2, 3]})
    with caplog.at_level("DEBUG"):
        run.cycle()
    return run, db, caplog


def test_no_credential_survives_anywhere_after_a_full_cycle(dirty_cycle):
    run, db, caplog = dirty_cycle
    run.bot.save_state()
    stores = {
        "shadow_db": _dump_db(db),
        "state.json": (run.tmp / "state.json").read_text(encoding="utf-8"),
        "decisions.jsonl": (run.tmp / "d.jsonl").read_text(encoding="utf-8") if (run.tmp / "d.jsonl").exists() else "",
        "log": caplog.text,
    }
    assert stores["shadow_db"] and stores["state.json"]
    for name, text in stores.items():
        for secret in SECRETS + ("p@" + PW,):
            assert secret not in text, f"{secret!r} lọt vào {name}"


def test_event_identity_is_identical_with_and_without_userinfo(tmp_path, monkeypatch):
    clean_db, dirty_db = tmp_path / "clean.db", tmp_path / "dirty.db"
    clean = DirtyRun(tmp_path / "c", monkeypatch, db=str(clean_db), links=CLEAN, items={"1": [0, 1, 2, 3]})
    clean.cycle()
    shadow().close_all()
    dirty = DirtyRun(tmp_path / "d", monkeypatch, db=str(dirty_db), links=DIRTY, items={"1": [0, 1, 2, 3]})
    dirty.cycle()
    assert _article_ids(clean_db) == _article_ids(dirty_db) and len(_article_ids(dirty_db)) == 4


def test_delivery_and_dedup_state_unchanged_by_userinfo(tmp_path, monkeypatch):
    """Cùng bài, có hay không có userinfo: bot lọc, gửi, và ghi nhớ 'đã gửi' y hệt (id sinh từ link GỐC trong bộ nhớ)."""
    a = DirtyRun(tmp_path / "a", monkeypatch, db=None, links=CLEAN, items={"1": [0, 1, 2, 3]})
    a.cycle()
    b = DirtyRun(tmp_path / "b", monkeypatch, db=None, links=DIRTY, items={"1": [0, 1, 2, 3]})
    b.cycle()
    ids = lambda r: [x for x in r.outcome()["sent"]["1"]]
    assert ids(a) == ids(b)
    assert a.outcome()["n_sends"] == b.outcome()["n_sends"] and a.outcome()["filter"] == b.outcome()["filter"]


def test_restart_is_idempotent_and_state_roundtrips(dirty_cycle, monkeypatch):
    """Lần chạy Actions kế tiếp (CÙNG DB, state đã lưu): dedup của bot chặn tin đã thấy nên hook không nhận lại chúng;
    ngay cả khi nạp lại trực tiếp cùng các link thì adapter đếm trùng, không tạo bản ghi mới; state vẫn sạch."""
    run, db, _ = dirty_cycle
    run.bot.save_state()
    before = _article_ids(db)
    assert len(before) == 4
    shadow().reset_totals()
    again = DirtyRun(run.tmp, monkeypatch, db=str(db), links=DIRTY, items={"1": [0, 1, 2, 3]})
    again.cycle()
    assert again.hook_calls == [(0, [])]                       # tin đã gửi không quay lại (dedup của bot, trước hook)
    assert _article_ids(db) == before
    replay = [(make_item(i, again.now, DIRTY.get(i)), []) for i in range(4)]
    again.bot.shadow_observe(replay)                           # nạp lại trực tiếp cùng link có userinfo
    assert shadow().flush(30)                                  # GD15: chờ luồng ghi riêng
    assert _article_ids(db) == before
    tot = shadow().totals()
    assert tot["duplicate"] == 4 and tot["ingested"] == 0 and tot["failed"] == 0
    again.bot.save_state()
    after = (again.tmp / "state.json").read_text(encoding="utf-8")
    assert PW not in after and PW not in _dump_db(db)


def test_hook_off_leaves_no_shadow_artifacts_and_no_leak(tmp_path, monkeypatch, caplog):
    run = DirtyRun(tmp_path / "off", monkeypatch, db=None, links=DIRTY, items={"1": [0, 1, 2, 3]})
    with caplog.at_level("DEBUG"):
        run.cycle()
    run.bot.save_state()
    assert not list(run.tmp.glob("*.db"))
    for secret in SECRETS:
        assert secret not in (run.tmp / "state.json").read_text(encoding="utf-8") + caplog.text
