# A1 Write-Path Inventory ? 2026-12-06

Version: 0.1 | Status: DRAFT | Scope: static AST inventory of direct SQL mutation call sites in the four current EventStore/Ledger/T06 modules.

## Method and limitations

- Parsed the current worktree versions of `event_store.py`, `event_store_t06.py`, `event_store_transition.py`, and `event_store_ledger.py` with Python AST.
- Listed literal SQL and partially dynamic f-strings passed to `execute`/`executemany` where the statement begins with INSERT/UPDATE/DELETE/REPLACE.
- This is a call-site inventory, not runtime coverage. It may miss SQL assembled in variables/helpers, triggers, indirect wrappers, and SQL in other modules. It does not prove all writes are inventoried.
- `event_store_ledger.py` is a separate prototype kernel; its SQL is not evidence of integration into EventStore.

## Mutation call sites

| File:line | API | SQL shape |
|---|---|---|
| `event_store.py:599` | `execute` | `INSERT INTO schema_meta(key, value) VALUES ('schema_version', ?)` |
| `event_store.py:692` | `execute` | `INSERT INTO actor(actor_id,actor_type,display_label,created_at,created_by_actor_id) VALUES (?,?,?,?,?)` |
| `event_store.py:786` | `execute` | `INSERT INTO {dynamic} ({dynamic}) VALUES ({dynamic})` |
| `event_store_ledger.py:310` | `execute` | `INSERT INTO ledger_schema_meta(key,value) VALUES ('schema_version',?)` |
| `event_store_ledger.py:348` | `execute` | `INSERT INTO actor(actor_id,actor_type,display_label,active,created_at,created_by_actor_id) VALUES (?,?,?,?,?,?)` |
| `event_store_ledger.py:565` | `execute` | `INSERT INTO ledger_entry(ledger_seq,batch_id,entry_type,recorded_at,actor_id,payload_hash) VALUES (?,?,?,?,?,?)` |
| `event_store_ledger.py:569` | `execute` | `UPDATE ledger_clock SET last_ledger_seq=? WHERE clock_id=1` |
| `event_store_ledger.py:637` | `execute` | `INSERT INTO decision_record(decision_id,decision_type,subject_type,subject_id,decision_action,previous_decision_id,revokes_decision_id,ledger_seq,decided_by_actor_id,decided_at,rationale,method_version,payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)` |
| `event_store_ledger.py:749` | `execute` | `INSERT INTO ledger_entry_object(ledger_seq,object_type,object_id,entry_role) VALUES (?,?,?,?)` |
| `event_store_ledger.py:768` | `execute` | `UPDATE ledger_entry SET payload_hash=? WHERE ledger_seq=?` |
| `event_store_t06.py:343` | `execute` | `INSERT INTO update_evidence(update_id,article_id,created_at) VALUES (?,?,?)` |
| `event_store_t06.py:419` | `execute` | `INSERT INTO event_update (update_id,event_id,update_type,effective_time,reported_time,fact_delta_json, evidence_article_ids_json,confidence_band,verification_status,supersedes_update_id) VALUES (?,?,?,?,?,?,?,?,?,?)` |
| `event_store_t06.py:428` | `execute` | `INSERT INTO event_update_t06_identity (update_id,time_precision,source_timezone,normalized_fact_delta_hash, transition_family_key,transition_state_key,transition_instance_id, transition_classification,target_update_id) VALUES (?,?,?,?,?,?,?,?,?)` |
| `event_store_t06.py:438` | `execute` | `INSERT INTO update_decision (decision_id,update_id,decision_action,previous_decision_id,revokes_decision_id, publication_status,decided_by_actor_type,decided_by_actor_id,rationale,decided_at) VALUES (?,?, 'assert',NULL,NULL,'withheld','system',?,'Initial publication withheld',?)` |
| `event_store_t06.py:446` | `execute` | `INSERT INTO update_evidence(update_id,article_id,created_at) VALUES (?,?,?)` |
| `event_store_t06.py:556` | `execute` | `INSERT OR IGNORE INTO event_update_review_evidence(review_id,article_id,created_at) VALUES (?,?,?)` |
| `event_store_t06.py:569` | `execute` | `INSERT INTO event_update_review (review_id,event_id,proposed_update_type,effective_time,time_precision,source_timezone, fact_delta_json,normalized_fact_delta_hash,transition_family_key,transition_state_key, transition_instance_id,transition_classification,review_reason,time_issue,related_update_id, replaces_voided_update_id,evidence_article_ids_json,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)` |
| `event_store_t06.py:583` | `execute` | `INSERT INTO event_update_review_evidence(review_id,article_id,created_at) VALUES (?,?,?)` |
| `event_store_t06.py:772` | `execute` | `INSERT INTO event_update (update_id,event_id,update_type,effective_time,reported_time,fact_delta_json, evidence_article_ids_json,confidence_band,verification_status,supersedes_update_id) VALUES (?,?,?,?,?,?,?,?,?,?)` |
| `event_store_t06.py:782` | `execute` | `INSERT INTO event_update_t06_identity (update_id,time_precision,source_timezone,normalized_fact_delta_hash, transition_family_key,transition_state_key,transition_instance_id, transition_classification,target_update_id,related_update_id,replaces_voided_update_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)` |
| `event_store_t06.py:797` | `execute` | `INSERT INTO update_relationship_decision (decision_id,reaction_update_id,decision_action,previous_decision_id, revokes_decision_id,action,related_update_id,decided_by_actor_type,decided_by_actor_id, rationale,evidence_article_ids_json,decided_at) VALUES (?,?, 'assert',NULL,NULL,'retain',?,'human',?,?,?,?)` |
| `event_store_t06.py:812` | `execute` | `INSERT INTO update_evidence(update_id,article_id,created_at) VALUES (?,?,?)` |
| `event_store_t06.py:829` | `execute` | `INSERT INTO update_decision (decision_id,update_id,decision_action,previous_decision_id,revokes_decision_id, publication_status,decided_by_actor_type,decided_by_actor_id,rationale,decided_at) VALUES (?,?, 'assert',NULL,NULL,'withheld','system',?,?,?)` |
| `event_store_t06.py:907` | `execute` | `INSERT INTO update_evidence(update_id,article_id,created_at) VALUES (?,?,?)` |
| `event_store_t06.py:912` | `execute` | `INSERT OR IGNORE INTO event_update_review_evidence(review_id,article_id,created_at) VALUES (?,?,?)` |
| `event_store_t06.py:916` | `execute` | `INSERT INTO event_update_review_decision (decision_id,review_id,decision_action,previous_decision_id,revokes_decision_id, outcome,existing_update_id,resolved_effective_time,resolved_time_precision, resolved_source_timezone,resolved_transition_classification,resolved_transition_family_key, resolved_transition_state_key,transition_instance_id,created_update_id,decided_by_actor_type,decided_by_actor_id,rationale, evidence_article_ids_json,decided_at) VALUES (?,?,?, ?,NULL,?,?,?,?,?,?,?,?,?,?,'human',?,?,?,?)` |
| `event_store_t06.py:1029` | `execute` | `INSERT INTO event_update (update_id,event_id,update_type,reported_time,fact_delta_json, evidence_article_ids_json,confidence_band,verification_status) VALUES (?,?,?,?,?,?,?,?)` |
| `event_store_t06.py:1039` | `execute` | `INSERT INTO event_update_t06_identity (update_id,time_precision,normalized_fact_delta_hash, transition_classification,related_update_id) VALUES (?,?,?,?,?)` |
| `event_store_t06.py:1048` | `execute` | `INSERT INTO update_evidence(update_id,article_id,created_at) VALUES (?,?,?)` |
| `event_store_t06.py:1054` | `execute` | `INSERT INTO update_relationship_decision (decision_id,reaction_update_id,decision_action,previous_decision_id, revokes_decision_id,action,related_update_id,decided_by_actor_type,decided_by_actor_id, rationale,evidence_article_ids_json,decided_at) VALUES (?,?, 'assert',NULL,NULL,'retain',?,'human',?,?,?,?)` |
| `event_store_t06.py:1163` | `execute` | `INSERT INTO update_relationship_decision (decision_id,reaction_update_id,decision_action,previous_decision_id, revokes_decision_id,action,related_update_id,decided_by_actor_type,decided_by_actor_id, rationale,evidence_article_ids_json,decided_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)` |
| `event_store_t06.py:1271` | `execute` | `INSERT INTO update_decision (decision_id,update_id,decision_action,previous_decision_id,revokes_decision_id, publication_status,decided_by_actor_type,decided_by_actor_id,rationale,decided_at) VALUES (?,?, 'revoke',?,?,?,?,?,?,?)` |
| `event_store_t06.py:1303` | `execute` | `INSERT INTO update_decision (decision_id,update_id,decision_action,previous_decision_id,revokes_decision_id, publication_status,decided_by_actor_type,decided_by_actor_id,rationale,decided_at) VALUES (?,?,?, ?,NULL,?,?,?,?,?)` |
| `event_store_t06.py:1350` | `execute` | `INSERT INTO update_record_status_decision (decision_id,update_id,status,decided_by_actor_type,decided_by_actor_id,rationale,decided_at) VALUES (?,?,'voided','human',?,?,?)` |
| `event_store_transition.py:111` | `execute` | `INSERT INTO transition_fact_path_registry (path_id,subject_type,canonical_fact_path,normalization_version,rationale,created_by_actor_id,created_at) VALUES (?,?,?,?,?,?,?)` |
| `event_store_transition.py:155` | `execute` | `INSERT INTO transition_family_registry (family_key,event_id,path_id,subject_id,normalization_version,created_by_actor_id,created_at) VALUES (?,?,?,?,?,?,?)` |
| `event_store_transition.py:165` | `execute` | `INSERT INTO transition_state_registry (state_key,family_key,normalized_state_json,normalization_version,created_by_actor_id,created_at) VALUES (?,?,?,?,?,?)` |

## Integration implications

- EventStore domain writes currently use the coordinator-owned connection but do not share the isolated ledger kernel batch API or receive a coordinator-injected `ledger_seq`.
- T06 and transition writes use scoped writer capabilities/`run_batch`, but those batches are transaction boundaries only; they do not allocate a database-wide ledger sequence or verify an object manifest.
- The ledger kernel `append_batch` independently owns a raw `sqlite3.Connection` and requires mapped domain tables to have `ledger_seq` plus a foreign key to `ledger_entry`; current EventStore schema v7 does not meet that contract.
- Before integration, each inventoried mutation must be classified as: immutable fact insert, decision insert, metadata/registry insert, ledger-internal mutation, or forbidden mutation. Each must be mapped to one logical batch contract and an object identity.
- Dynamic SQL and helper-mediated writes require a second manual/runtime trace pass before this inventory can be called complete.

## Count

- Static mutation call sites identified: **37**.
- Modules scanned: **4**.
