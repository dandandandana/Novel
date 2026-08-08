# Formal GUI contract discovery

Status: Phase 0 baseline, 2026-08-01. The current `gui/` is a visual prototype; this document records the contracts that a replacement GUI may consume. Runtime, Outline Core, Knowledge Service, Project Lifecycle, and Canonical Writeback remain authoritative.

## Repository evidence

- Git history is only three commits, with one commit touching the relevant GUI/middleware paths. It cannot provide a meaningful hotspot or bug-magnet ranking. The current worktree and tests are the primary evidence.
- Baseline GUI build: `npm run build` passes.
- Focused backend baseline: 117 passed, 12 failed. All observed failures are in the already-modified Outline proposal validation/preview path; preserve this as a pre-GUI baseline.
- The worktree contains extensive user-owned backend changes and removed outputs. GUI work must not normalize or revert them.

## Twenty discovery answers

| # | Classification | Answer |
|---|---|---|
| 1 | EXISTING | Vue 3 + Vue Router + Vite is the authoritative frontend toolchain. The current app is JavaScript-only and has no frontend test runner. |
| 2 | PROTOTYPE_ONLY | `App.vue`, `main.js`, `views/BookshelfView.vue`, `BookView.vue`, `WorkspaceView.vue`, `VisualDirectionWorkspace.vue`, `data/workspaceMock.js`, and prototype route markup are disposable after formal parity. |
| 3 | REUSABLE | `StatusPill`, `ConfirmDialog`, `CommandPalette`, `BookCard`, `BookCover`, format helpers, appearance profile data, and the visual token experiments are references or low-level primitives only. Reuse requires accessibility and contract review. |
| 4 | EXISTING | Prototype routes are `/`, `/book/:storyId`, `/book/:storyId/chapter/:volume/:chapter`, and `/visual-directions`. None is the frozen formal route map. |
| 5 | PROTOTYPE_ONLY | `gui/src/lib/api.js` is a generic untyped `fetch` wrapper with books, workspace, task-view, content, and generic command methods. No domain typed clients exist. |
| 6 | EXISTING | `gui_middleware.contracts.export_json_schemas()` exports 13 writing/read-model schemas. It currently emits field names and selected enums but not useful JSON types; Project, Outline, Knowledge, upload, events, commands, content, and autosave are absent. |
| 7 | PROTOTYPE_ONLY | The frontend currently duplicates no complete Runtime enum, but hard-codes route/view names and command names. Appearance enums are UI-owned and valid. Formal code must not introduce Runtime/Outline/Knowledge legality matrices. |
| 8 | EXISTING | Approval POST is `command_id`, `story_id`, `timeline_id`, `task_id`, `snapshot_token`, `draft_sha256`. Middleware checks current snapshot, capability, and active draft hash; Runtime/Writeback resolves and validates its own `approval_request`. No audit evidence topology is sent by the client. |
| 9 | EXISTING | Author edit POST is `command_id`, `story_id`, `timeline_id`, `task_id`, `expected_snapshot_token`, `base_artifact_id`, `base_draft_sha256`, `edited_content`. A scoped REST alias places scope IDs in the path and accepts the remaining five fields. |
| 10 | EXISTING | Formal GUI snapshot projection is `TaskSnapshotView`: scope IDs, task IDs, `runtime_state`, checkpoint, artifact identities, active draft, projected Runtime capabilities, snapshot token, production effect, and update time. The raw Runtime task is not a frontend contract. |
| 11 | EXISTING | Writing uses `runtime_capabilities` in task snapshots and `available_actions` in chapter workspace. Outline and Knowledge snapshots expose `capabilities`. Unknown or disabled capabilities must fail closed. |
| 12 | EXISTING | Server authority is the `developer_mode` constructor/configuration flag. It gates `DeveloperDiagnostics` and projects `developer_available`; the local `developer_ui_visible` preference grants no data access. |
| 13 | REUSABLE | Outline has scoped upload, analyze, editable proposal, deterministic validate, preview, exact confirm, cancel, snapshots, command receipts, locks, stale tokens, plan/document hashes, and verification result. External-upload proposal creation exists; creating a proposal directly from the current formal Outline is MISSING. |
| 14 | REUSABLE | Knowledge has scoped upload, analyze, editable proposal, validate/plan/preview, exact Reference confirmation or Canon approval, cancel, snapshots/import list, formal document library/detail, and verification result. Retrieval-test/evidence read models are MISSING. |
| 15 | EXISTING | HTTP errors use `{ error: PresentedError }` for GUI middleware failures. Presented fields include code, safe message, recoverability, recommendation, logical scope, production effect, and developer reference. Knowledge currently has a narrower safe envelope. |
| 16 | EXISTING | `ScopeGuard` validates logical IDs and registry ownership for story, timeline, task, artifact, and exact hashes. Outline delegates scope validation to Shared Upload Intake. Knowledge has its own capability-aware scope guard. Physical paths are not accepted from clients. |
| 17 | REUSABLE | `GET .../events?after_token=` is snapshot polling with optional `snapshot_changed` notification. Events are hints only; gaps/duplicates require a snapshot refetch. There is no SSE/WebSocket authority channel. |
| 18 | MISSING | `EditorWorkspaceDraftStore` exists but has no HTTP routes and lacks `workspace_revision`, optimistic-concurrency conflict, `stale_base`, archive/receipt lifecycle, and rebind behavior. The prototype has no recoverable autosave client. |
| 19 | PROTOTYPE_ONLY | All current routes conflict with or omit formal routes. `/visual-directions` is retained only as design evidence until themes are available in the shared formal tree. |
| 20 | REUSABLE / MISSING | Presentation-only gaps: typed schema richness, generated clients, formal routes, App Shell, theme application, responsive UI. Real application gaps: recoverable autosave contract/routes/conflicts; manual Outline-to-Proposal entry; retrieval test/evidence projections; broader Developer diagnostics modules. These require thin application/read-model work, not new Core authority. |

## Contract safety conclusions

Approval can be implemented without leaking or reconstructing release evidence: the existing wire contract is sufficient. Active Audited Draft remains a server-derived eligibility projection expressed by capability plus the Runtime-owned approval request; no second pointer is needed.

The current schema endpoint is not safe enough for TypeScript generation. Phase 1 must add deterministic request/response schemas derived from existing Python contracts and transport signatures before production components call mutations. Unknown schema versions, states, and dangerous actions fail closed.

