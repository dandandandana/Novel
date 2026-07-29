# GUI Middleware Contract v1.0

The middleware is a transport-neutral application boundary. Queries are read-only; commands express explicit user intent and are revalidated by Runtime.

## Stable views

`BookshelfView`, `BookHomeView`, `ChapterDirectoryView`, `ChapterWorkspaceView`, `TaskSnapshotView`, `ReviewView`, `RevisionView`, `ApprovalView`, `WritebackView`, `ActionCapability`, `PresentedError`, `ProductionEffectView`, and `DeveloperSnapshot` all carry `schema_version` and `unknown_field_policy`.

Clients ignore unknown ordinary fields. Unknown states fall back to `unknown`. Unknown or unsupported actions are disabled. `export_json_schemas()` is the frontend generation source; frontend code must not maintain a second enum list.

## Query contract

- Bookshelf reads the global story registry and optional disposable published summaries only.
- A selected story query validates `story_id` and `timeline_id` before reading story-local data.
- Workspace separates `canonical_status`, `working_status`, `active_task_id`, and GUI-only `selected_task_id`.
- Large content is represented by opaque `content_ref` plus SHA-256; raw diagnostic content is lazy and developer-only.

## Command contract

Supported intents are `start_chapter`, `resume_task`, `cancel_task`, `retry_task`, `authorize_revision`, and `approve_draft`. There is no generic `continue` command and no new writeback-confirmation gate.

Dangerous commands carry the Core-owned `snapshot_token` and exact artifact hashes. Revision authorization additionally carries explicit action IDs. Approval binds the exact revised draft. `approve_draft` enters the already-existing Canonical Writeback path; it does not grant Middleware production-write authority.

Delivery is at-least-once. A receipt deduplicates `command_id + request_hash`. A reused ID with a different hash fails with `COMMAND_ID_REUSE_CONFLICT`. A dispatched but unresolved receipt is reconciled from authoritative Runtime state before any continuation. The receipt is not a Runtime or Writeback journal.

## Events and safety

The first implementation observes snapshot changes and labels notifications `middleware_observer`. Events are at-least-once notifications only. Duplicate events are ignored; sequence gaps, uncertain reconnects and unrecoverable ordering cause a snapshot refetch.

Production safety text is projected only from `ProductionEffectView` evidence. Errors and connection failures never imply that production is unchanged.

