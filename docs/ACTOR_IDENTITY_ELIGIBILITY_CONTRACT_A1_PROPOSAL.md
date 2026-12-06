# ACTOR identity and eligibility contract â€” A1 design decision proposal

**Status:** design proposal for review; not runtime implementation; does not pass A1.
**Scope:** offline EventStore/A1 design only. No Telegram, bot runtime, production database, secrets, workflow or provider changes.

## 1. Problem confirmed on the integration branch

The EventStore v7 `actor` row is an immutable identity record with:

- `actor_id` primary key;
- `actor_type` (`human`, `system`, `model`);
- `display_label`;
- `created_at`;
- `created_by_actor_id`.

The separate `event_store_ledger.py` prototype defines another `actor` table with an additional `active` boolean. It blocks UPDATE/DELETE on the actor row while its registration and append paths require `active=1`.

These contracts conflict. A mutable or fixed `active` flag cannot represent append-only eligibility, revocation and reinstatement history. If the actor row is immutable, an actor cannot be deactivated by changing that row; if it is mutable, identity history is no longer immutable.

## 2. Proposed separation of concerns

Treat three questions as distinct:

1. **Identity:** which actor record is this? Stored once in immutable `ACTOR`.
2. **Eligibility:** was this actor permitted to perform this class of action at ledger sequence N? Stored as append-only eligibility/revocation decisions, scoped by actor and capability/action class.
3. **Authentication/trust:** what external evidence proves the caller is the human/system represented by actor_id? This is an external trust-boundary concern and must not be inferred from a caller-supplied string or from ACTOR registration alone.

Consequences:

- Remove `active` from the proposed canonical ACTOR schema and from all authorization decisions.
- Do not update or delete ACTOR identity rows to revoke access.
- Introduce a separately specified append-only actor eligibility decision stream, using the common decision-chain contract and database-wide `ledger_seq`.
- Define explicit capability/action scopes; do not treat eligibility for one action as global authorization.
- Resolve eligibility as-of the transaction's allocated sequence under the same serialized write transaction. A revoked/ineligible actor must fail closed.
- Reinstatement is a new decision, never mutation or deletion of a prior revocation.
- Keep authentication proof and trusted identity mapping outside the eligibility history; define the trusted caller boundary before production use.

## 3. Batch actor versus decision actor

The ledger entry's `actor_id` identifies the principal responsible for the append batch. Each decision row's `decided_by_actor_id` identifies the decision-maker. They may be required to match for the current single-actor prototype, but that is a policy choice, not an identity-schema invariant. If they must match, enforce it explicitly and test it. If delegated/system execution is permitted, record the initiating principal and decision-maker separately with an explicit delegation model; never silently substitute one for the other.

Human-only decision types must require both:
- ACTOR identity with `actor_type='human'`; and
- current eligibility for the relevant human-review capability at the decision's ledger sequence.

A registered human identity alone is not proof of current authorization.

## 4. Required tests before implementation can be accepted

- ACTOR identity attributes cannot be updated or deleted.
- Eligibility assertion, revocation and reinstatement append history and preserve earlier as-of projections.
- A revoked actor cannot perform a protected action after the revocation sequence.
- A historical query before revocation still reports the historical eligibility state.
- Scope isolation: eligibility for capability A does not authorize capability B.
- Human-only decision types reject system/model actors and human actors lacking the required scope.
- A failed eligibility check rolls back the entire batch, including sequence allocation and object manifest.
- Concurrent revocation and protected action serialize deterministically under `BEGIN IMMEDIATE`; no action slips through based on a stale pre-transaction check.
- Caller-supplied actor IDs without trusted authentication context are rejected at the external boundary.

## 5. Explicit non-claims and blockers

This proposal does not define the final table names/columns, external authentication mechanism, key management, delegated authority model, or production identity provider. Those require reconciliation with the governing schema proposal and threat model before implementation.

The existing isolated ledger kernel still accepts raw SQLite connections and is not integrated into EventStore domain writes. No migration or runtime adoption is authorized by this document. A1 remains NOT PASSED until the schema contract, integrated write boundary, eligibility history, trusted identity boundary, as-of projections, adversarial tests and independent exact-SHA review all pass.
