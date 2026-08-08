# Knowledge Contract v0.1

Knowledge imports are batch-oriented and scoped to either one registered
story/timeline or authorized `__shared__/global`. Normal clients provide logical
IDs only; paths, DB names, resolved versions, and index policy are server-owned.

## Lifecycle

`STAGED → ANALYZING/PROPOSAL_READY → VALIDATING →
READY_FOR_CONFIRMATION → AWAITING_APPROVAL → PUBLISHING → VERIFYING → VERIFIED`

Validation, publish, and verification failures are explicit states. Proposal
edits return the import to `PROPOSAL_READY` and clear validation, plan, preview,
approval, transaction, and verification identities.

## Proposal and plan

AI may propose `knowledge_kind`, content splits, metadata, semantic conflicts,
and retrieval queries. The user may edit all semantic material. Deterministic
validation checks structure and scope. The Planner alone resolves:

- document type and formal destination;
- stable document key;
- version and supersedes;
- duplicate state and dependency hashes;
- approval and target-scope index policy.

Semantic conflicts are advisory. Destination, version, ownership, dependency,
and schema conflicts are authoritative and may block publish.

## Exact approval and delivery

Approval binds the resolved plan SHA-256 plus every included normalized document
SHA-256. `approve_latest` and `publish_latest` do not exist. Client delivery is
at-least-once: equal command ID plus equal request reconciles the prior result;
equal command ID plus different request raises `COMMAND_ID_REUSE_CONFLICT`.

## Snapshot

The Core snapshot token binds lifecycle state and current proposal, validation,
plan, approval, transaction, and verification identities. It detects stale UI
commands but does not replace document hashes, plan hashes, approval, or CAS.

