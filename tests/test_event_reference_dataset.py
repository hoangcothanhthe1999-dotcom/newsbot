import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "golden" / "events_reference_2026.jsonl"


def load_reference():
    with REFERENCE.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def test_reference_events_have_unique_ids_and_source_provenance():
    rows = load_reference()
    ids = [row["event_id"] for row in rows]

    assert len(rows) >= 15
    assert len(ids) == len(set(ids))
    for row in rows:
        assert row["label_status"] == "curated_reference"
        assert row["topic"]
        assert row["verification_level"]
        assert row["sources"]
        for source in row["sources"] + row.get("update_sources", []):
            assert source["url"].startswith("https://")
            assert source["outlet"]
            assert source["independence_group"]


def test_reference_set_covers_priority_topics_and_tracks_update_events():
    rows = load_reference()
    topics = {row["topic"] for row in rows}

    assert any("border" in topic for topic in topics)
    assert any("scam" in topic for topic in topics)
    assert any("foreign_affairs" in topic for topic in topics)
    assert any("economy" in topic for topic in topics)
    assert any(row.get("expected_updates") for row in rows)


def test_reference_set_does_not_use_vietnamese_press_as_evidence():
    rows = load_reference()
    forbidden = ("vnexpress", "tuoitre", "thanhnien", "dantri", "vietnamnet", "vov.vn")
    outlets_and_urls = [
        (source["outlet"] + " " + source["url"]).lower()
        for row in rows
        for source in row["sources"] + row.get("update_sources", [])
    ]

    assert all(not any(domain in value for domain in forbidden) for value in outlets_and_urls)


def test_ukraine_recruitment_event_keeps_official_claim_and_wire_origin_distinct():
    event = next(
        row
        for row in load_reference()
        if row["event_id"] == "ukraine-recruitment-trafficking-investigation-20261202"
    )
    sources = event["sources"]
    by_outlet = {source["outlet"]: source for source in sources}

    assert by_outlet["Press OCM / Cambodian Prime Minister's Office"]["source_type"] == "official_primary_statement"
    assert by_outlet["Associated Press"]["independence_group"] == by_outlet[
        "South China Morning Post republishing AP"
    ]["independence_group"]
    assert "not been independently verified" in event["summary"]
    assert "not as a substantive new development" in event["notes"]
