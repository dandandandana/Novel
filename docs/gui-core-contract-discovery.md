# GUI Core Contract Discovery

Status values below describe the implementation that existed before the GUI middleware foundation.

| # | Question | Status | Current Core contract |
|---|---|---|---|
| 1 | Runtime snapshot | PARTIAL | `RuntimeOrchestrator.inspect()` exposes task/run/identity, lifecycle state/stage, latest checkpoint, attempts, artifact identities and hashes, last error, stop reason and safety flags. It does not aggregate GUI capabilities, approval identity or production effect. |
| 2 | Active task selection | MISSING | `RuntimeStore.list_tasks()` lists tasks but does not identify the authoritative current task for a chapter. |
| 3 | Multiple tasks per chapter | EXISTING | Tasks have independent `task_id` directories and the same story/timeline/volume/chapter coordinates may occur more than once. |
| 4 | Active/current pointer | MISSING | There is no chapter-level active-task pointer. `runtime/current-task` is legacy planning compatibility, not a task authority. |
| 5 | Legal commands | PARTIAL | Legality is enforced inside Runtime/Writeback command methods and transition validation; it is not exposed as a query contract. |
| 6 | Capability API | MISSING | No capability query exists. |
| 7 | Retry policy | EXISTING | `STAGE_REGISTRY` owns `retry_policy` and optional `max_attempts`; `RuntimeOrchestrator.retry()` revalidates state, stage, attempts and checkpoint dependencies. |
| 8 | Resume/cancel entry | EXISTING | `RuntimeService.resume()` and `RuntimeService.cancel()` delegate to Runtime. |
| 9 | Revision authorization entry | EXISTING | `RuntimeService.authorize_revision()` delegates to `RuntimeOrchestrator.authorize_revision()`. |
| 10 | Revision binding | EXISTING | Authorization binds task/story/timeline, revision-plan SHA-256, source rendered-draft SHA-256, selected action IDs and its own deterministic hash. |
| 11 | Approval entry | EXISTING | `RuntimeService.approve()` delegates to `CanonicalWritebackManager.approve()`. |
| 12 | Approval binding | EXISTING | Exact-artifact approval binds task/story/timeline, revised-draft SHA-256, revision-plan SHA-256, re-audit-report SHA-256, authorized actions and canonical prose hash. |
| 13 | State Delta after approval | EXISTING | `CanonicalWritebackManager.prepare()` validates or creates a proposal after `USER_APPROVED`; `dry_run()` and `writeback()` use the same path. |
| 14 | Writeback machine boundary | EXISTING | `RuntimeService.writeback()` → `CanonicalWritebackManager.writeback()` → validated plan, staging, CAS/manifest checks, ordered commit, verification and rollback. |
| 15 | Second confirmation | NOT_APPLICABLE | No second user authorization gate exists after exact draft approval. |
| 16 | Prepare/commit commands | PARTIAL | Internal manager methods `prepare`, `dry_run`, and `writeback` exist. Public `RuntimeService` exposes dry-run and writeback, but they are not additional user approval gates. |
| 17 | Verification fields | EXISTING | Status, expected/actual/unexpected changes, expected/actual manifest hashes, canonical prose hash, retrieval result, cross-story leak count and runtime-index leak count. |
| 18 | Production effect proof | PARTIAL | Commit and rollback paths retain structured evidence. Pre-commit unchanged evidence is available from manifests/dry-run, but there is no unified presentation contract. |
| 19 | Artifact identity | EXISTING | `artifact_id` is a deterministic digest of relative path, content SHA-256, stage and task identity; records include type, attempt, validator and provenance. |
| 20 | Checkpoint identity | EXISTING | `checkpoint_id`, state, task identity SHA-256, bound artifact IDs/hashes, creation time and transaction sequence. |
| 21 | Monotonic task version | EXISTING | `runtime_task.transaction_sequence` increments on every authoritative task commit. |
| 22 | Snapshot/version token | PARTIAL | The monotonic sequence and exact identities exist, but no deterministic aggregate snapshot token is exposed. |
| 23 | Command/operation identity | PARTIAL | Task/run IDs, writeback transaction ID and approval ID exist. General Runtime commands do not share a command ID. |
| 24 | Events | MISSING | Runtime does not publish domain events. |
| 25 | Inspect/artifact-only data | EXISTING | Attempts, checkpoint, artifact registry, last error, safety and writeback evidence are obtained from inspect plus verified runtime artifacts. |
| 26 | Errors | EXISTING | `RuntimeOrchestratorError.as_dict()` provides version, code, stage, task, attempt, retryable, message, source IDs and details. Revision/writeback errors are translated into it. |
| 27 | Story/timeline ownership | PARTIAL | Registry validation and task identity hashes enforce stored ownership; command methods reload by story/task. A GUI-facing guard for every logical ID is absent. |

## Discovery conclusion

The Core has sufficient identity, version, validation, authorization and verification material. The missing GUI requirements are thin authoritative query exposure, not new Runtime semantics:

- Core-owned capability projection that reuses command gate rules.
- Core-owned deterministic snapshot token based on `transaction_sequence` and exact artifact identities.
- Core-owned chapter task resolution that returns ambiguity instead of guessing by timestamps.
- Middleware presentation, command receipts and observer notifications.

No state-machine, validator, approval or writeback boundary change is required.

