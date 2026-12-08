# Event Coverage Benchmark — Reference Set 2026

**Status:** Curated reference set for offline evaluation; not a measured recall result.  
**Created:** 2026-12-06  
**Purpose:** Provide real, source-traceable Cambodia-related events against which configured-source collection and global discovery can be compared.

## Separation from the existing classifier goldens

- `golden/golden_set.jsonl` and `golden/golden_holdout.jsonl` are article-level relevance examples for the AI filter. They are not a historical event-recall dataset.
- `golden/events_reference_2026.jsonl` is an event-level reference set. Each row represents a real announcement, meeting, report, or publication supported by one or more public references.
- Do not combine these datasets or infer that a story was collected merely because it appears in this reference set.

## Curation rules

1. Keep a stable `event_id` for each distinct event or publication milestone.
2. Separate an event from claims made within an official statement. A statement can verify that an actor made a claim; it does not independently verify the underlying contested claim.
3. Track `independence_group`: syndicated copies, reprints, and multiple stories from the same official news agency are not independent confirmations.
4. For disputed or unverified allegations, the summary explicitly records the attribution and verification limitation.
5. Keep sources outside Vietnamese press; official Cambodian, Thai, international-organization, Canadian, French and independent international reporting are acceptable.
6. Keep substantive updates linked to the existing event rather than counting them as unrelated new events. Example: the 5 December 2026 announcement of UNCLOS Commission site visits is an update to the 24–27 November third-session event.
7. Use the set as a starting sample, not as a statistically representative sample of all Cambodia news.

## Fields

- `event_id`: stable event identifier used by the benchmark utility.
- `event_date` or `event_date_start/end`: event date, distinct from article publication date.
- `topic`, `priority`, `fact_class`: stratification fields.
- `verification_level`: evidence quality/attribution status.
- `summary`: concise event definition; preserve claims as attributed where appropriate.
- `keywords`: multilingual search anchors, not a substitute for human matching.
- `sources`: public evidence references and their information-origin grouping.
- `expected_updates` / `update_sources`: known substantive updates to test update detection.
- `label_status`: curated reference; still requires candidate-article matching to produce a recall score.

## Reproducible evaluation protocol

1. Select one fixed historical window and use the same window for all collection paths.
2. Capture results from configured direct sources and existing topic Google News queries as the **baseline**.
3. Capture results from the new Global Discovery path separately (all language Google News queries and GDELT) as **discovery**.
4. Preserve the raw candidate title, URL, publisher, publication/seen timestamp, retrieval path and retrieval time. Never substitute GDELT `seendate` for publisher publication time.
5. Independently assign each candidate an `event_id`; use an empty ID if no reference event matches. Do not guess matches automatically.
6. Run `scripts/benchmark_global_discovery.py` with the reference set, baseline candidate JSONL and discovery candidate JSONL.
7. Report event recall, incremental event recall, new events, overlapping events, publisher diversity and article relevance precision only when every candidate has a reviewed boolean `relevant` label.
8. Report coverage by topic, language and source class. Treat the current reference set as a pilot sample; do not publish a system-wide recall percentage from it.

## Current limitations

- The reference set is manually curated from the linked public sources; it is not a complete list of all relevant events.
- No actual baseline/discovery candidate capture has yet been attached to this set. Therefore there is **no measured recall, precision, latency or incremental-coverage result** at this stage.
- A live 24-hour collector cannot replay an event from weeks earlier without a separate historical query/capture mode. Do not alter production query windows to force historical replay.
- The current reference set spans multiple topics and languages but remains small and uneven; expand it before drawing statistical conclusions.
