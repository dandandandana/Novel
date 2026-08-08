# Outline Middleware Contract v0.1

## Boundary

Outline Middleware owns the editable import interaction, preview presentation, exact confirmation adaptation, command idempotency, and interaction artifacts. It does not own Outline schema, target resolution, version rules, storage, transaction, rollback, or indexing.

The authority chain is:

```text
Shared Upload Intake
  -> editable OutlineProposal
  -> OutlinePlanBuilder (thin Core adapter)
  -> plan_outline_import()
  -> exact confirmation
  -> import_outline_documents()
```

`planning.py` is justified because it isolates the non-trivial Proposal-to-Core translation from interaction persistence. It contains no independent target, version, transaction, or index algorithm.

## Scope and intake

- Scope is exactly `{kind: story, story_id, timeline_id}` and is validated through Shared Upload Intake / Registry authority.
- The domain route always binds `upload_intent=outline_import`.
- Consumption re-resolves `upload_id` with exact scope, intent, and SHA-256 integrity.
- No command accepts a filesystem, registry, database, target, or index path.

## Lifecycle

```text
STAGED -> ANALYZING -> PROPOSAL_READY
PROPOSAL_READY -> VALIDATING -> READY_FOR_CONFIRMATION
READY_FOR_CONFIRMATION -> IMPORTING -> VERIFYING -> VERIFIED
                         \-> IMPORT_FAILED
Any allowed non-publishing state -> CANCELLED
```

Analysis and validation failures are recoverable product states. `VERIFIED` and `CANCELLED` are terminal. Legal actions are projected by the domain snapshot, not inferred by GUI API.

## Proposal and invalidation

An editable batch proposal binds `import_id`, source upload identity/hash, and documents. Each document carries a path-safe proposal ID, title, level, content, coordinate intention, add/replace intention, explicit version intention where needed, and inclusion flag.

The AI may propose semantics only. Target existence, resolved key/version, dependency hashes, legality, and publication results come from Outline Core. Any proposal update deletes validation, resolved plan, preview, and verification evidence and changes the snapshot token.

## Planning, preview, and confirmation

Every included document and the final atomic batch are passed through `plan_outline_import()`. The plan hash binds scope, upload identity/hash, normalized document hashes, Core-resolved actions and coordinates, target dependency hashes, version-map dependency, and Core publication arguments.

Replacement is explicit and exposes Current -> Proposed unified Diff, current/proposed versions, and target dependency hash. Confirmation accepts only:

- `command_id`
- `expected_snapshot_token`
- `approved_plan_sha256`
- the exact set of `(proposal_document_id, normalized_document_sha256)`

The client cannot resend or reinterpret resolved coordinates, target paths, replace flags, or versions. Before publication, upload integrity and the Core plan are recomputed; any dependency drift rejects confirmation.

## Publication and recovery

Only `import_outline_documents()` publishes. Its existing atomic target/version/index transaction and rollback remain authoritative. Middleware stores a pending command receipt before invocation, reconciles a lost response from durable state, and never overwrites a prior command result with a different request.

If Core raises, the state is `IMPORT_FAILED` with `core_transaction_failed`. If Core returns but product verification persistence fails, the state records `core_publication_committed_verification_incomplete`, allowing explicit reconciliation without pretending rollback occurred.

Normal snapshots, previews, and verification results omit physical paths and database details.
