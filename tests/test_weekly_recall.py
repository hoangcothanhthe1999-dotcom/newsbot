"""Đo bỏ sót hằng tuần (scripts/weekly_recall.py) trên bộ tin chuẩn do_bo_sot/recall_gold.jsonl (newsbot-ops)."""
import importlib.util
import json
import re
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("weekly_recall", ROOT / "scripts" / "weekly_recall.py")
assert _spec and _spec.loader
wr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wr)


def test_load_gold_validates_rows(tmp_path):
    p = tmp_path / "g.jsonl"
    p.write_text(json.dumps({"id": "a", "date": "2026-12-12", "label": "x", "lang": "en", "pattern": "Anutin"}) + "\n",
                 encoding="utf-8")
    gold = wr.load_gold(str(p))
    assert len(gold) == 1 and gold[0]["id"] == "a"
    p.write_text(json.dumps({"id": "b", "date": "2026-13-40", "pattern": "x"}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        wr.load_gold(str(p))
    p.write_text(json.dumps({"id": "c", "date": "2026-12-12", "pattern": "("}) + "\n", encoding="utf-8")
    with pytest.raises(re.error):
        wr.load_gold(str(p))


def _state(tmp_ts):
    return {"owner": "1", "chats": {"1": {"keywords": ["kw"], "langs": ["km"]}}, "channels": [],
            "items": {"a": {"id": "a", "title": "Anutin rules out border reopening", "ts": tmp_ts,
                            "link": "https://n.example/a", "to": {"1": tmp_ts + 3600}}}}


def test_data_check_sent_collected_and_missing(tmp_path):
    from datetime import datetime, timezone
    ts = datetime(2026, 12, 12, 5, tzinfo=timezone.utc).timestamp()
    db = tmp_path / "s.db"
    con = sqlite3.connect(db)
    con.execute("create table article (ingested_at text, title_original text, original_url text)")
    con.execute("insert into article values ('2026-12-11T00:00:00Z','old','u0')")
    con.execute("insert into article values ('2026-12-12T05:00:00Z','Anutin rules out border reopening','u1')")
    con.execute("insert into article values ('2026-12-12T06:00:00Z','Minebea plant','u2')")
    con.commit()
    con.close()
    gold = [{"id": "s", "date": "2026-12-12", "pattern": "rules out border reopening"},
            {"id": "c", "date": "2026-12-12", "pattern": "Minebea"},
            {"id": "m", "date": "2026-12-12", "pattern": "nothing like this"},
            {"id": "o", "date": "2026-11-01", "pattern": "x"}]
    st = _state(ts)
    st["items"]["old"] = {"id": "old", "title": "cũ", "ts": ts - 5 * 86400, "link": "u", "to": {"1": ts - 5 * 86400}}
    data, _, _ = wr.data_check(gold, st, str(db))
    assert data["s"]["status"] == "gửi" and abs(data["s"]["delay_h"] - 1.0) < 1e-6
    assert data["c"]["status"] == "thu, chưa gửi"
    assert data["m"]["status"] == "không thu"
    assert data["o"]["status"] == "hết dữ liệu"


def test_gate_check_detects_regression(monkeypatch):
    import bot
    gold = [{"id": "x", "date": "2026-12-12", "pattern": "a", "sample_title": "Hun Manet meets Anutin", "lang": "en"},
            {"id": "y", "date": "2026-12-12", "pattern": "a", "sample_title": "t", "sample_gnews": True},
            {"id": "z", "date": "2026-12-12", "pattern": "a"}]
    monkeypatch.setattr(bot, "collect_keyword", lambda kw, fetched, now, **k: [])
    out = wr.gate_check(gold, _state(0))
    assert out == {"x": "chặn: cổng từ khóa", "y": "qua (Google News, không qua cổng từ khóa)",
                   "z": "không có tiêu đề mẫu"}
    monkeypatch.setattr(bot, "collect_keyword", lambda kw, fetched, now, **k: list(fetched["u"]))
    assert wr.gate_check(gold, _state(0))["x"] == "qua"


def test_report_is_short_and_written(tmp_path):
    st = tmp_path / "state.json"
    st.write_text(json.dumps(_state(0)), encoding="utf-8")
    gold = tmp_path / "recall_gold.jsonl"
    gold.write_text("".join(json.dumps({"id": f"g{n}", "date": "2026-12-12", "label": "x", "lang": "en",
                                        "pattern": f"tin {n}"}) + "\n" for n in range(3)), encoding="utf-8")
    out = tmp_path / "do_bo_sot" / "r.md"
    assert wr.main(["--state", str(st), "--gold", str(gold), "--out", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert md.startswith("# Đo bỏ sót hằng tuần") and md.count("\n| ") == 3 + 1
