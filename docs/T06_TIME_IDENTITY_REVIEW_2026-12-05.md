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
