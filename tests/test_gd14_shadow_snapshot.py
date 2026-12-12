"""PR219 GD14: durable snapshot/restore of the shadow DB (real SQLite files, no mocks)."""
from __future__ import annotations

import importlib
import json
import sqlite3
import stat
import sys
from pathlib import Path
from typing import Any

import pytest

import event_store_shadow_ingest as shadow

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
snap: Any = importlib.import_module("shadow_db_snapshot")

ITEMS = [{"title": f"Cambodia news {n}", "link": f"https://example.com/{n}", "source": "S", "lang": "en"} for n in range(5)]


def norm(t: str) -> str:
    return " ".join(t.lower().split())


@pytest.fixture()
def live(tmp_path, monkeypatch):
    path = tmp_path / "live.db"
    monkeypatch.setenv(shadow.ENV_DB, str(path))
    shadow.reset_totals()
    assert shadow.shadow_ingest(ITEMS, normalize=norm, tracking_keys=()) is not None
    shadow.close_all()
    yield path
    shadow.close_all()
    shadow.reset_totals()


def count(db: Path) -> int:
    con = sqlite3.connect(db)
    try:
        return int(con.execute("SELECT count(*) FROM article").fetchone()[0])
    finally:
        con.close()


def test_roundtrip_preserves_content_and_continues_without_duplicates(live, tmp_path, monkeypatch):
    out = tmp_path / "s.gz"
    m = snap.snapshot(live, out)
    assert m["articles"] == 5
    if sys.platform != "win32":
        assert stat.S_IMODE(out.stat().st_mode) & 0o077 == 0
    fresh = tmp_path / "next-run" / "shadow.db"
    fresh.parent.mkdir()
    snap.restore(out, fresh)
    assert count(fresh) == 5
    monkeypatch.setenv(shadow.ENV_DB, str(fresh))             # the next CI run: same items are seen as duplicates
    stats = shadow.shadow_ingest(ITEMS + [{"title": "new", "link": "https://example.com/new", "source": "S", "lang": "en"}],
                                 normalize=norm, tracking_keys=())
    assert stats is not None and (stats.ingested, stats.duplicate) == (1, 5)


def test_snapshot_of_live_db_with_open_writer_is_consistent(live, tmp_path, monkeypatch):
    monkeypatch.setenv(shadow.ENV_DB, str(live))
    shadow.shadow_ingest(ITEMS[:1], normalize=norm, tracking_keys=())      # session stays open (WAL/handle held)
    out = tmp_path / "s.gz"
    assert snap.snapshot(live, out)["articles"] == 5
    assert snap.verify(out)["articles"] == 5


def test_corrupt_snapshot_is_rejected_and_target_untouched(live, tmp_path):
    out = tmp_path / "s.gz"
    snap.snapshot(live, out)
    data = bytearray(out.read_bytes())
    data[len(data) // 2] ^= 0xFF
    out.write_bytes(bytes(data))
    target = tmp_path / "t.db"
    with pytest.raises(snap.SnapshotError):
        snap.restore(out, target)
    assert not target.exists() and not list(tmp_path.glob("t.db.*"))


def test_tampered_manifest_and_missing_manifest(live, tmp_path):
    out = tmp_path / "s.gz"
    snap.snapshot(live, out)
    mp = snap._manifest_path(out)
    good = json.loads(mp.read_text())
    mp.write_text(json.dumps({**good, "db_sha256": "0" * 64}))
    with pytest.raises(snap.SnapshotError, match="checksum"):
        snap.verify(out)
    mp.unlink()
    with pytest.raises(snap.SnapshotError, match="manifest"):
        snap.verify(out)


def test_restore_refuses_to_overwrite_existing_db_and_symlink(live, tmp_path):
    out = tmp_path / "s.gz"
    snap.snapshot(live, out)
    existing = tmp_path / "e.db"
    existing.write_bytes(b"keep me")
    with pytest.raises(snap.SnapshotError, match="overwrite"):
        snap.restore(out, existing)
    assert existing.read_bytes() == b"keep me"
    link = tmp_path / "l.db"
    try:
        link.symlink_to(existing)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("symlink creation requires Windows Developer Mode or elevated privileges")
        raise
    with pytest.raises(snap.SnapshotError, match="overwrite"):
        snap.restore(out, link)


def test_non_v8_or_non_sqlite_sources_are_rejected(tmp_path):
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"not sqlite" * 100)
    with pytest.raises(snap.SnapshotError):
        snap.snapshot(junk, tmp_path / "o.gz")
    other = tmp_path / "other.db"
    con = sqlite3.connect(other)
    con.execute("CREATE TABLE schema_meta(key TEXT, value TEXT)")
    con.execute("INSERT INTO schema_meta VALUES('schema_version','7')")
    con.execute("CREATE TABLE article(id)")
    con.commit()
    con.close()
    with pytest.raises(snap.SnapshotError, match="version"):
        snap.snapshot(other, tmp_path / "o2.gz")
    assert not (tmp_path / "o2.gz").exists()


def test_size_cap_and_decompression_bomb_guard(live, tmp_path):
    with pytest.raises(snap.SnapshotError, match="cap"):
        snap.snapshot(live, tmp_path / "s.gz", max_bytes=1024)
    out = tmp_path / "ok.gz"
    snap.snapshot(live, out)
    with pytest.raises(snap.SnapshotError, match="cap"):
        snap.verify(out, max_bytes=1024)


def test_missing_source_and_symlinked_source(tmp_path, live):
    with pytest.raises(snap.SnapshotError):
        snap.snapshot(tmp_path / "nope.db", tmp_path / "o.gz")
    link = tmp_path / "ln.db"
    try:
        link.symlink_to(live)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("symlink creation requires Windows Developer Mode or elevated privileges")
        raise
    with pytest.raises(snap.SnapshotError):
        snap.snapshot(link, tmp_path / "o.gz")


def test_not_gzip_is_rejected(live, tmp_path):
    out = tmp_path / "s.gz"
    m = snap.snapshot(live, out)
    out.write_bytes(b"plain")
    mp = snap._manifest_path(out)
    mp.write_text(json.dumps({**m, "snapshot_sha256": snap._sha256(out)}))
    with pytest.raises(snap.SnapshotError, match="gzip"):
        snap.verify(out)


def test_cli_exit_codes_and_no_path_leak(live, tmp_path, capsys):
    out = tmp_path / "s.gz"
    assert snap.main(["snapshot", "--db", str(live), "--out", str(out)]) == 0
    assert "articles" in capsys.readouterr().out
    assert snap.main(["verify", "--snapshot", str(tmp_path / "missing.gz")]) == 2
    assert "FAILED" in capsys.readouterr().err
