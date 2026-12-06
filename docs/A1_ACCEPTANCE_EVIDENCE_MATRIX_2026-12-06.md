# A1 Acceptance Evidence Matrix - 2026-12-06

Version: 0.1
Status: DRAFT - test-name mapping from PR #219 exact HEAD 534f12b914e75fd97cb7012ac4bd9d4d82440bdd; not an acceptance verdict.
Scope: compare the reduced A1 audit matrix with existing test names. Test names indicate intended coverage only; a passing test does not establish full contract compliance.

## Evidence classification

- COVERED (narrow): a test explicitly exercises the named behavior.
- PARTIAL: a related guard/regression exists, but the complete A1 requirement is not implemented or proven.
- GAP: no direct test name was found in the inspected test modules.
- NOT ACCEPTED: regardless of focused tests, the required database-wide ledger integration/as-of model is absent.

## Criterion mapping

| Criterion | Existing test evidence | Assessment | Remaining proof |
|---|---|---|---|
| C1 claim/evidence across articles | test_claims_and_evidence_keep_attribution_and_source_independence; test_claim_can_link_cross_article_evidence_only_within_same_event; test_claim_and_evidence_must_match_the_same_event_article | PARTIAL | Eligibility/revocation and independence history must be ledgered and projected as-of; current checks are structural/fail-closed only. |
| C2 decision history | test_relationship_revoke_chain_can_revoke_restored_assertion_and_reassert; test_revoke_must_target_current_chain_head; test_revoke_can_withdraw_restored_prior_assertion_after_revoke | PARTIAL | Kernel chain is isolated; domain decision streams are not integrated with canonical decision_record and no domain as-of projection exists. |
| H1 append-only integrity | test_append_only_triggers_reject_update_and_delete; test_schema_meta_is_immutable; test_t06_append_only_triggers_protect_review_and_relationship_ledgers; test_ledger_rows_are_immutable_and_decision_guard_has_real_fk; test_ledger_schema_metadata_is_immutable | PARTIAL | Supported API guards exist, but database-wide ledger, all required object tables, and complete direct-SQL threat model remain outstanding. |
| H2 event operations disabled in A1 | test_merge_and_split_are_rejected_in_a1_before_writes; test_event_operation_rejects_all_generic_writes_in_a1; test_generic_append_cannot_bypass_t06_or_a1_operation_gates | COVERED (guard only) | A2 operation model remains deferred; prove all entry points fail before sequence allocation after integrated ledger exists. |
| H3 correction/retraction | test_correction_cannot_supersede_an_update_from_another_event; test_t06_publisher_retraction_is_an_update_with_target_not_publication_revoke; test_t06_correction_rejects_voided_target; test_t06_only_one_active_correction_or_retraction_per_target; test_publication_revoke_rejected_when_it_would_restore_published_voided_record | PARTIAL | Integrate all decisions and dependency projections with database-wide ledger_seq/as-of reads. |
| H4 verification | test_claim_verification_fails_closed_without_supported_scope_and_eligibility; test_t06_reaction_cannot_self_assert_verified_status | PARTIAL | Current fail-closed guard is not the complete evidence eligibility, independence and revocation workflow. |
| H5 article identity | test_foreign_keys_prevent_orphan_event_relations | GAP / insufficient | No direct test found for live-blog version identity, duplicate identity rows, syndication-parent cycles or identity provenance. |
| H6-MVP alias/language | none found in inspected test names | GAP | NFC lookup key, BCP-47 language, script, original alias/provenance, immutable alias history and human-reviewed alias decisions. |
| H7 atomicity/concurrency | test_append_batch_commits_all_rows_together; test_append_batch_rolls_back_all_rows_when_later_insert_fails; test_schema_initialization_rolls_back_all_ddl_when_integrity_check_fails; test_t06_concurrent_exact_candidate_is_serialized_across_200_calls; test_t06_two_concurrent_review_approvals_cannot_create_duplicate_identity; test_t06_separate_process_review_approvals_serialize_duplicate_identity; test_batch_failure_rolls_back_clock_entry_objects_facts_and_decisions; test_concurrent_writers_get_unique_monotonic_sequences | PARTIAL | Kernel and T06 concurrency are separate; inject failures at every integrated write boundary and prove sequence, manifest, decisions and domain rows roll back together. |
| T05 partial verification | test_claim_verification_fails_closed_without_supported_scope_and_eligibility; test_claim_can_link_cross_article_evidence_only_within_same_event | PARTIAL | No complete scope-qualified, currently eligible evidence projection as-of ledger sequence. |
| T06 update identity/idempotency | test_t06_close_open_close_day_precision_routes_third_transition_to_review; test_t06_exact_transition_duplicate_adds_evidence_without_new_update; test_t06_approved_recurrence_requires_instance_id_and_later_evidence_attaches; test_t06_unmappable_transition_is_held_for_review_not_exact_merged; test_t06_candidate_exact_identity_keeps_different_source_timezones_separate; test_t06_review_approval_duplicate_guard_includes_resolved_timezone; test_t06_transition_instance_id_requires_matching_source_timezone; test_t06_needs_more_evidence_can_only_advance_with_new_linked_evidence; test_t06_publisher_retraction_is_an_update_with_target_not_publication_revoke; test_t06_revoke_detach_cannot_resurrect_a_voided_parent; test_t06_voided_reaction_no_longer_blocks_parent_void_and_cannot_be_relinked | PARTIAL - strong regression coverage | Full T06 acceptance still requires integrated ledger sequencing, as-of projections, complete matrix execution and independent exact-SHA review. |
| P1-R7 event attributes/assessment | none found in inspected test names | GAP | No complete attribute decision stream, composite subject key, fallback to EVENT_IDENTITY, or current_assessment_id/last_updated_at projection by ledger_seq. |

## Ledger kernel test boundary

The 33 tests in tests/test_event_store_ledger.py cover the isolated synthetic ledger kernel: shared sequence within a batch, rollback, immutable ledger rows, decision guards, chain/revoke behavior, payload hash, manifest-to-row validation, placeholder rejection, actor checks and concurrent sequence allocation.

These tests do NOT prove EventStore integration. The kernel currently owns a raw SQLite connection, expects an ACTOR.active column that conflicts with EventStore's immutable ACTOR schema, and requires domain tables to carry ledger_seq/FKs that EventStore v7 does not have. The three tests in tests/test_a1_schema_inventory.py explicitly establish that the current schema is partial and lacks a database-wide ledger sequence.

## Overall verdict

- A1: NOT PASSED.
- T06: NOT ACCEPTED as a complete gate; many important regression cases are present, but no complete exact-HEAD acceptance verdict.
- A2: NOT PASSED and intentionally deferred.
- Independent exact-SHA review: NOT VERIFIED.
- CI: the prior exact code HEAD 2f38eaf passed CI run #1006. The current HEAD 534f12b contains a documentation-only commit; no CI run/status was visible when this matrix was drafted.

## Next implementation gates

1. Resolve ACTOR identity, append-only eligibility/revocation and trusted caller boundary without treating actor_id as authentication.
2. Refactor the ledger kernel into a coordinator-owned batch API using the EventStore-owned connection; no independent raw-connection transaction ownership.
3. Define fresh integrated schema version and fail closed on v7 without automatic migration.
4. Add ledger_seq/FKs to every required fact, decision and assignment; stabilize evidence-link identities.
5. Route each logical EventStore/T06 write operation through one batch; verify declared object manifest against actual inserted rows.
6. Implement as-of projections and run the full A1 acceptance matrix, then independent review on the exact resulting SHA.

No Telegram, bot.py, workflow, secrets, runtime-state or production database changes.
