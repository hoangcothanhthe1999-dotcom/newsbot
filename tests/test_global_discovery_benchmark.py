import pytest

from scripts.benchmark_global_discovery import evaluate, read_jsonl


def test_benchmark_measures_incremental_event_recall_without_guessing_labels():
    golden = [
        {"event_id": "border-1", "topic": "border", "priority": "high"},
        {"event_id": "economy-1", "topic": "economy", "priority": "medium"},
        {"event_id": "scam-1", "topic": "scam", "priority": "high"},
    ]
    baseline = [
        {"event_id": "border-1", "source": "official.example"},
        {"event_id": "border-1", "source": "wire.example"},
    ]
    discovery = [
        {"event_id": "economy-1", "source": "newspaper.example"},
        {"event_id": "border-1", "source": "another.example"},
        {"source": "unmapped.example"},
    ]

    report = evaluate(golden, baseline, discovery)

    assert report["baseline"]["event_recall"] == pytest.approx(0.3333)
    assert report["combined"]["event_recall"] == pytest.approx(0.6667)
    assert report["combined"]["incremental_event_recall"] == pytest.approx(0.3333)
    assert report["discovery"]["new_golden_events_vs_baseline"] == 1
    assert report["unmapped_candidate_articles"]["discovery"] == 1
    assert report["baseline"]["article_relevance_precision"] is None


def test_benchmark_reports_precision_only_when_all_articles_are_labeled():
    report = evaluate(
        [{"event_id": "e1", "topic": "policy"}],
        [{"event_id": "e1", "source": "a.example", "relevant": True},
         {"event_id": "e2", "source": "b.example", "relevant": False}],
        [{"event_id": "e1", "source": "c.example", "relevant": True}],
    )
    assert report["baseline"]["article_relevance_precision"] == 0.5
    assert report["discovery"]["article_relevance_precision"] == 1.0


def test_benchmark_rejects_empty_golden_set():
    with pytest.raises(ValueError, match="golden set"):
        evaluate([{"event_id": "   "}], [], [])


def test_read_jsonl_rejects_invalid_json(tmp_path):
    path = tmp_path / "bad.jsonl"
    path.write_text("{not-json}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON"):
        read_jsonl(path)
