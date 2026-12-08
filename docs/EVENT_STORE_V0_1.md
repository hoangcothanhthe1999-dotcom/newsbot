# Event Store v0.1 — offline prototype

**Status:** Draft / offline only  
**Schema version:** 1  
**Runtime integration:** none

## Purpose

The event_store.py module provides the physical SQLite layer for the Newsbot Event Update Engine research milestone. It is intentionally separate from bot.py and must not be imported by the Telegram send path.

The store preserves article provenance, event links, claims, evidence, assessments and event merge/split decisions as append-only records.

## Tables

| Table | Purpose |
|---|---|
| article | Immutable source article metadata and fingerprints |
| event | Stable event identity and initial status |
| event_article | Article-to-event classification and review rationale |
| event_update | Substantive updates, corrections and reactions |
| claim | Attributed factual claims with verification status |
| entity / entity_alias | Canonical actors/places and language/script aliases |
| evidence | Article evidence, source family and independence group |
| assessment | Versioned assessment, uncertainty and conflict record |
| event_operation | Explicit, audited merge/split operations; no silent relinking |

## Integrity rules

- Domain tables reject SQL UPDATE and DELETE.
- Foreign keys prevent orphan event/article/claim/evidence records.
- A claim must refer to an article already linked to the same event.
- Evidence attached to a claim must come from the same article as that claim.
- A correction may supersede only an earlier update belonging to the same event.
- Merge/split is represented by a new event_operation; old event IDs and rows remain.
- confidence_band is categorical (high, medium, low, uncertain), not a calibrated probability.
- JSON columns are parsed before insertion; invalid JSON is rejected.

## Minimal local use

~~~python
from event_store import EventStore

with EventStore("event_store.sqlite") as store:
    store.append("article", article_record)
    store.append("event", event_record)
    print(store.integrity_check())
~~~

The caller supplies a local filesystem path. HTTP(S) database URLs are rejected.

## Explicitly not implemented

- Event candidate retrieval or event matching.
- Five-label classifier and materiality decision.
- Khmer/Thai/English/Chinese entity resolution.
- The 16-case golden_event_updates.jsonl replay and metrics.
- Shadow mode, current same_event_rule() comparison or production feature flag.
- Telegram, workflow, scheduler, Apps Script, Worker, Secrets or live state integration.

These are separate gates. A passing schema/CI test does not establish event matching accuracy or production readiness.
