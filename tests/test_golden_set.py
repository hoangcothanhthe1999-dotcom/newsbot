"""Test offline: bộ tin chuẩn đúng khuôn, đủ cả hai loại nhãn, và hàm chấm điểm tính đúng."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import eval_golden


def test_golden_format_and_balance():
    rows = eval_golden.load()
    assert len(rows) >= 30
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids))
    for r in rows:
        assert r["label"] in ("keep", "drop") and r["clarity"] in ("clear", "borderline", "C-tu-chon")
        assert r["title"] and r["basis"]
    assert sum(r["label"] == "keep" for r in rows) >= 10
    assert sum(r["label"] == "drop" for r in rows) >= 10


def test_score_recall_precision():
    rows = [{"id": "a", "label": "keep"}, {"id": "b", "label": "keep"}, {"id": "c", "label": "drop"}, {"id": "d", "label": "drop"}]
    res = eval_golden.score(rows, {"a", "c"})
    assert res["recall"] == 0.5 and res["precision"] == 0.5
    assert [r["id"] for r in res["missed"]] == ["b"] and [r["id"] for r in res["junk"]] == ["c"]



def test_eval_golden_workflow_is_offline_by_default_and_has_no_paid_fallbacks():
    workflow_path = os.path.join(ROOT, ".github", "workflows", "eval-golden.yml")
    with open(workflow_path, encoding="utf-8") as stream:
        workflow = stream.read()
    assert "workflow_dispatch:" in workflow
    assert "run_live_ai:" in workflow
    assert "default: false" in workflow
    assert "tests/test_golden_set.py tests/test_golden_holdout.py" in workflow
    assert "CF_API_TOKEN" not in workflow
    assert "OPENROUTER_API_KEY" not in workflow
    assert "GROQ_API_KEY" not in workflow
    assert "TELEGRAM_BOT_TOKEN" not in workflow
