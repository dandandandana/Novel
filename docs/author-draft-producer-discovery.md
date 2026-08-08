# Author Draft Producer Runtime Extension v0.1 — Core Contract Discovery

## Scope and authority

This discovery covers `runtime.py`, `runtime_pipeline.py`, `runtime_service.py`,
`audit.py`, `revision.py`, `writeback.py`, `writeback_runtime.py`, `service.py`,
and the directly affected Runtime, Audit, Revision, Approval, Writeback, resume,
retry, artifact, and isolation fixtures.

The repository has only three commits, so Git history is not strong architectural
evidence. Python contracts, validators, persisted task manifests, and tests are the
authoritative sources for this extension.

## Findings

| # | Question | Classification | Current contract |
|---|---|---|---|
| 1 | Current Runtime states | EXISTING | `RuntimeState` already contains the complete planning, generation, `AUDIT_RUNNING`, revision, re-audit, approval, writeback, failure, and cancellation lifecycle. No author-edit state exists or is required. |
| 2 | Transitions from `STOP_BEFORE_REVISION` | PARTIAL | Only `REVISION_AUTHORIZED` is legal. `submit_author_edit -> AUDIT_RUNNING` is missing. |
| 3 | Transitions from `AWAITING_USER_APPROVAL` | PARTIAL | Only `USER_APPROVED` is legal. `submit_author_edit -> AUDIT_RUNNING` is missing. |
| 4 | Audit draft resolution | PARTIAL | The stage registry and pipeline resolve `rendered_draft` by artifact type. There is no producer-independent current-draft resolver. |
| 5 | Rendering dependencies | EXISTING | Audit requires `rendered_draft`, `rendering_output`, and `rendering_validation`; `build_audit_input` also verifies skeleton linkage, coverage, and Generator validation evidence. The adapter can retain those upstream proofs while substituting the active draft content and explicit producer provenance. |
| 6 | Revision/Re-Audit draft resolution | PARTIAL | Revision preparation/execution read `rendered_draft`; Re-Audit reads `rendered_draft` plus `revised_draft`. These names currently double as authority. |
| 7 | Approval target resolution | PARTIAL | `approval_gate` and `CanonicalWritebackManager.approve` bind only `revised_draft` and Re-Audit evidence. Exact SHA binding exists, but the target is not producer-independent. |
| 8 | Writeback draft resolution | PARTIAL | `writeback_runtime.py` repeatedly hardcodes `revised_draft`, revision plan, revision diff, and Re-Audit evidence. Transaction mutation, CAS, journal, rollback, index-last, and verification are separable from these adapter assumptions. |
| 9 | Draft SHA computation | EXISTING | Runtime artifacts hash their stored UTF-8 bytes. Writeback canonical prose uses LF normalization with exactly one trailing newline. Author submission must apply that policy server-side before artifact hashing. |
| 10 | Artifact registration | EXISTING | `RuntimeStore.write_artifact` atomically writes an attempt-local immutable file and returns a hash/identity-bound record; `task.yaml` is the sole commit pointer and `artifacts.yaml` is derived. |
| 11 | Artifact immutability | EXISTING | Attempt paths reject overwrite, artifact bytes and identity are verified, and checkpoints bind IDs, hashes, and paths. |
| 12 | Provenance representation | PARTIAL | Artifact records have `source_artifacts`, but stage execution currently attaches every latest validated artifact rather than a draft-specific lineage contract. |
| 13 | Active artifact pointer | MISSING | The task manifest has no authoritative `active_draft` reference. |
| 14 | Canonical current-draft resolver | MISSING | `_artifact_map` selects by artifact type and numeric attempt. No exact active-draft ID/SHA/producer resolver exists. |
| 15 | Audit always produces a Revision Plan | EXISTING | `_next_stage(AUDIT_REPORT_VALIDATED)` is unconditionally `revision_plan`; a release pass cannot enter Approval directly. |
| 16 | Stale dependencies | PARTIAL | Retry detects changed checkpoint dependencies, but there is no immutable artifact-invalidation evidence or active-lineage projection. Old validated artifacts remain selectable. |
| 17 | Terminal/resume behavior | EXISTING | `STOP_BEFORE_REVISION` and `AWAITING_USER_APPROVAL` resume as zero-call boundaries. Running-state recovery rolls back to the selected checkpoint. The current checkpoint selector uses maximum state rank, which cannot represent an authorized backward lifecycle loop. |
| 18 | Tests encoding assumptions | EXISTING | `test_runtime_state_machine`, `test_runtime_pipeline`, `test_runtime_resume`, `test_runtime_retry`, `test_runtime_artifacts`, `test_revision_foundation`, and `test_writeback_foundation` encode the linear Audit→Revision and revised-draft-only publication assumptions. |

## Required minimal extension

1. Add an authoritative `active_draft` task-manifest reference and exact resolver.
2. Set it only after validated Generator, Reviser, or Author draft creation.
3. Add an idempotent `submit_author_edit` command with exact snapshot/base binding.
4. Persist immutable author draft, deterministic diff, and invalidation evidence.
5. Make checkpoint authority append-order/active-lineage aware instead of state-rank based.
6. Reuse `AUDIT_RUNNING`; do not add author-specific states.
7. Generalize Audit input provenance without changing Audit dimensions or release rules.
8. Branch validated full Audit: blocked → Revision Plan; released → producer-independent Approval request.
9. Generalize revision preparation to use the active base draft.
10. Generalize approval and Runtime writeback adapters around an exact approved-draft bundle.
11. Preserve Canonical Writeback mutation ordering, CAS, journal, rollback, index-last, and verification.

## Stop-condition assessment

No stop condition is currently met:

- active draft fits as a task-manifest authority plus immutable artifact evidence;
- Audit can retain validated Generator ancestry while auditing producer-independent content;
- exact approval can bind an artifact ID, artifact type, producer, SHA, and release evidence;
- Writeback transaction mechanics are separable from revised-draft naming;
- no exact-approval or Production safety rule needs weakening.

## Codebase recon summary

Repository age: 2026-07-27 through 2026-07-30. Commits: 3. Contributors: 1.
No fix/revert/hotfix history exists and no hotspot overlaps a bug-magnet list. Runtime
contracts and tests therefore take precedence over historical inference.
