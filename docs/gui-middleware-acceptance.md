# Novel GUI Middleware Foundation v0.1 Acceptance

## Result

PASS

## Core Contract Discovery

- runtime snapshot: existing inspect contract plus new thin Core aggregate
- active task: new Core resolver; unique, none, or `ACTIVE_TASK_AMBIGUOUS`
- capabilities: new Core-owned query projection
- retry: `STAGE_REGISTRY` and Runtime retry validation
- revision authorization: exact draft, plan, identity and action binding preserved
- approval: exact revised-draft approval preserved
- writeback boundary: existing `RuntimeService` and `CanonicalWritebackManager`
- verification: structured commit/rollback evidence
- events: no native Runtime events; observer notifications are explicitly labeled
- operation identity: existing task/run/approval/transaction IDs plus Middleware dedupe receipt

## Authority

- duplicated runtime state machine: false
- duplicated capability matrix: false
- duplicated validator: false
- duplicated approval authority: false
- duplicated writeback authority: false

## GUI Contracts

- bookshelf: PASS
- book home: PASS
- chapter directory: PASS
- workspace: PASS
- review: PASS
- revision: PASS
- approval: PASS
- writeback: PASS
- developer: PASS
- schema compatibility: PASS; JSON Schema export and unknown-action fail-closed policy tested

## Scope

- story isolation: PASS
- timeline isolation: PASS
- task ownership: PASS
- artifact ownership: PASS
- approval ownership: PASS through exact task-bound artifact contract
- bookshelf isolation: PASS; registry and disposable summaries only
- cross-story leaks: zero in deterministic tests

## Snapshot Safety

- snapshot source: Core-owned deterministic snapshot
- middleware-owned task version: false
- stale snapshot: rejected with `SNAPSHOT_CONFLICT`
- revision stale: exact draft/plan hashes rechecked
- approval stale: exact revised-draft hash rechecked
- cross-tab stale: transaction sequence changes the token

## Capability

- runtime authority: PASS
- projection only: PASS
- unknown capability safety: disabled

## Commands

- delivery semantic: at-least-once
- deduplication: `command_id + request_hash`
- command reuse conflict: `COMMAND_ID_REUSE_CONFLICT`
- crash recovery: dispatched receipts reconcile from Runtime state
- runtime operation reconciliation: PASS
- exactly-once claimed: false

## Events

- runtime event support: unavailable
- middleware observer support: PASS
- event source labeling: PASS
- duplicate handling: ignore
- sequence handling: per-task monotonic observer sequence
- gap recovery: refetch snapshot
- snapshot authority: PASS

## Production Effect

- verified unchanged: only when Core task evidence proves no writeback activity
- commit verified: verification artifact required
- rollback verified: rollback journal evidence required
- pending verification: no safety claim
- unknown safety behavior: no safety claim

## Writeback Boundary

- runtime-defined boundary: PASS
- middleware invented command: false
- direct production mutation: false

## Multi-Task Chapter

- active task authority: Core resolver
- selected task: GUI session, read-only selection
- ambiguity handling: `ACTIVE_TASK_AMBIGUOUS`
- historical task command safety: rejected unless it is the authoritative active task

## Developer Mode

- explicit opt-in: PASS
- raw artifact protection: PASS
- raw prompt protection: developer-only artifact access
- filesystem protection: callers cannot supply a path
- force transition exposed: false
- force writeback exposed: false

## Tests

- middleware: 19 passed
- runtime focused: 53 passed across core and additional Runtime groups
- revision: 20 passed
- approval/writeback: 10 passed
- audit/generator: 132 passed
- outline/planning/revision-plan: 80 passed
- supporting/index/judgment/migration: 56 passed
- full deterministic repository regression: PASS by partitioned execution, 370 tests total

The initial monolithic run used the system temp directory and was rejected by the repository workspace guard. A second monolithic run exceeded the 10-minute tool limit without failure output. The same complete test-file set was then executed in workspace-scoped partitions and all 370 tests passed. No real semantic executor was called.

## Production Safety

- canon: NO CHANGES
- history: NO CHANGES
- outline: NO CHANGES
- character state: NO CHANGES
- world state: NO CHANGES
- registry: NO CHANGES
- index: NO CHANGES

The before/after manifests have identical file counts and aggregate SHA-256 values in every protected domain.

## Remaining Gaps

- Runtime has no native domain-event publisher; v0.1 therefore emits non-authoritative `middleware_observer` notifications.
- There is no explicit stored chapter active-task pointer. The Core resolver safely handles the existing data model by returning a unique non-historical task or `ACTIVE_TASK_AMBIGUOUS`; it never guesses by timestamp.
- Formal transport and the actual GUI remain intentionally outside this Foundation goal.

