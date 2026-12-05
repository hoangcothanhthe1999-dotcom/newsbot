# T06 source-timezone identity correction — 2026-12-05

## Finding

T06 computes hour/day effective-time intervals using the source IANA timezone. However, exact-candidate matching, approval-time duplicate detection, transition-instance identity comparison and the SQLite active-identity trigger did not consistently include source_timezone. Two reports with the same local wall-clock value and fact but different timezone interpretations could therefore be merged or rejected as if they represented the same identity.

## Correction

- Include source_timezone in record_candidate exact identity.
- Include resolved_source_timezone in the approval-time duplicate check.
- Require transition_instance_id to match the approved occurrence's source timezone.
- Include source_timezone in the SQLite active-identity trigger.
- Require the timezone fields in schema inventory validation.
- Bump EventStore schema version 4 to 5. Existing v4 databases are rejected; no automatic migration is performed.

## Verification

Regression tests cover candidate exact matching, review approval duplicate checks and transition_instance_id reuse across differing timezones. The same timezone still merges evidence; different timezone interpretations remain distinct.

This corrects the T06 timezone identity defect only. It does not complete database-wide ledger integration, as-of projections, actor authentication or A1 acceptance.
## EventStore metadata integrity follow-up

- Treat `schema_meta` as append-only: install `BEFORE UPDATE` and `BEFORE DELETE` guards, and require both triggers when reopening an existing database.
- Bump the EventStore schema from v5 to v6 because v5 databases do not prove the metadata immutability invariant. Existing v5 databases are rejected; no automatic migration is performed.
- Regression coverage attempts direct UPDATE and DELETE through the exposed SQLite connection and requires both to fail while preserving schema_version=6.

This is a schema-integrity hardening slice only. It does not close the raw-connection write boundary for ordinary domain/ledger rows and does not establish A1 acceptance.
