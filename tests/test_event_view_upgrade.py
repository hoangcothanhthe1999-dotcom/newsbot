"""DB cũ còn view `event` bản trước audit 16/12 phải được tạo lại khi mở."""
import sqlite3
from contextlib import closing

from event_store import EventStore


def _view_sql(path):
    with closing(sqlite3.connect(path)) as c:
        return c.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name='event'").fetchone()[0]


def test_old_event_view_is_recreated_with_its_triggers(tmp_path):
    path = tmp_path / "old.db"
    EventStore(path)
    new_sql = _view_sql(path)
    with closing(sqlite3.connect(path)) as c:
        triggers = c.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='event' ORDER BY name"
        ).fetchall()
        assert len(triggers) == 3
        c.execute("DROP VIEW event")
        c.execute("CREATE VIEW event AS SELECT event_id, NULL AS last_updated_at FROM event_identity")
        for _, sql in triggers:
            c.execute(sql)
        c.commit()
    assert _view_sql(path) != new_sql
    EventStore(path)
    assert _view_sql(path) == new_sql
    with closing(sqlite3.connect(path)) as c:
        assert c.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='event' ORDER BY name"
        ).fetchall() == triggers
