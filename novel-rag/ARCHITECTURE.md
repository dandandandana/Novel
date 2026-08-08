# Novel RAG architecture (current)

This document describes the implementation boundary in the current working
tree.  It is not a schema.  Python contracts, validators, and the active
structured specifications are the machine authority; update this document
when those contracts change.

## Request path

```text
Vue GUI (gui/)
  -> GuiApiServer (loopback HTTP, cookie/session/origin checks)
  -> GuiApplicationService (transport-neutral composition root)
  -> middleware/application services
       Project | Knowledge | Outline | Proposal | Upload | Editor
  -> RuntimeService
  -> RuntimeOrchestrator + RuntimeStageDriver
  -> CodexStageExecutor / semantic stage
```

`novel_rag/gui_api/server.py` serves the built Vue assets and JSON endpoints.
It accepts only loopback hosts, requires a server-issued session cookie, and
checks the local origin/request marker for mutations.  It normalizes logical
IDs and wire DTOs before calling an application service.  It never decides
Runtime state transitions or writes production files.

## Layer ownership

| Layer | Main implementation | Owns | Must not own |
| --- | --- | --- | --- |
| GUI | `gui/` | views, local state, transport calls | canon, Runtime legality, hashes |
| Loopback API | `novel_rag/gui_api/server.py` | HTTP, session/origin boundary, safe error views | domain decisions or filesystem writeback |
| GUI middleware | `novel_rag/*_middleware/` | scope checks, command/query DTOs, presentation, idempotent receipts | semantic truth or state-machine transitions |
| Project | `project_lifecycle.py`, `project_middleware/` | project initialization and lifecycle transitions | model calls, story content invention |
| Knowledge | `knowledge/`, `knowledge_middleware/` | document planning, validation, publication/index transaction | direct GUI transport or cross-story reads |
| Outline | `outline.py`, `outline_middleware/` | four-level Outline identity, import/resolve/validate, publication decisions | bypassing Outline contracts |
| Proposal | `proposal_execution/`, `proposal_shared/` | provider call and strict editable proposal output | canonical publication, approval, index mutation |
| Runtime | `runtime_service.py`, `runtime.py`, `runtime_pipeline.py` | lifecycle, checkpoints, attempts, locks, retry, artifact hashes | semantic interpretation or unapproved writes |
| Writeback | `writeback.py`, `writeback_runtime.py` | exact approval, state delta, CAS/journal/rollback, index-last | model-generated mutation |

Application services compose the domain services.  A command is accepted only
after the relevant scope and wire contract have been validated.  Query and
presentation code may project state for the GUI, but Runtime remains the
authority for whether a command is currently legal.

## Runtime and semantic stages

`RuntimeService` constructs a `RuntimeOrchestrator` with an existing pipeline
driver.  The orchestrator persists every task, checkpoint, attempt, dependency
hash, artifact reference, and error before allowing the next transition.

The normal generation path is:

1. **Planning / Ruler** resolves the exact Outline stack and authoritative
   shared/story modules, then emits a validated `execution_contract`.
2. **Judgment** turns that contract into a validated `generation_plan` with
   chapter core, node order, coverage, merge/compress decisions, and budget.
3. **Skeleton** establishes causality, order, facts, and node coverage without
   trying to render finished prose.
4. **Rendering** expresses the validated skeleton in the selected style.  It
   cannot re-run Judgment or expand unauthorized A/B/C material.
5. **Audit** checks ruler, Outline/canon, continuity, character, judgment,
   structure, style, wording, and builds a revision plan.  Audit does not edit
   the draft.

The runtime stops at `STOP_BEFORE_REVISION` when a revision plan exists.  A
user must authorize exact action IDs before Reviser runs.  Re-Audit verifies
that those actions were resolved without introducing new or out-of-scope
changes.  The flow then stops at `AWAITING_USER_APPROVAL`.

Semantic executors preserve raw provider responses and validate canonical
artifacts.  Deterministic tests may use a fixed executor to exercise contracts;
production does not silently substitute a fake model backend.

## Approval and Canonical Writeback

Approval is bound to the exact active draft SHA-256, not to a conversational
“latest draft” notion.  `CanonicalWritebackManager` accepts the artifact only
after Runtime state, approval hash, revision lineage, and state-delta
contracts all match.

The transaction is:

```text
prepare -> dry-run -> validate -> journal -> CAS/ordered commit
        -> index last -> verify
                         \-> rollback + verify on failure
```

LLM stages have `production_write_allowed = false`.  Canon, history,
character/world state, Outline progress, registry data, and SQLite indexes are
mutated only by the canonical writeback transaction.  Runtime evidence remains
under the story runtime tree and is not indexed as canon.

## Project, Knowledge, Outline, and Proposal flow

- **Project Lifecycle** creates a registered story, timeline, empty state, and
  isolated index using idempotent initialization receipts.
- **Knowledge** accepts scoped uploads, normalizes and quarantines input,
  builds a proposal, validates document identity/dependencies, then lets the
  Knowledge core decide publication and indexing.
- **Outline** accepts source/upload material into a staged import, resolves a
  four-level stack (`series`, `volume`, `chapter`, `scene`), validates identity
  and version conflicts, and commits only through its transaction boundary.
- **Proposal executors** call the configured provider for Outline or Knowledge
  suggestions.  The result is an editable, provenance-bearing proposal; the
  provider never receives permission to publish or write back.
- **Upload Intake** owns byte limits, media metadata, scoped receipts, and
  source hashes shared by the Outline and Knowledge boundaries.

## Story isolation and storage

The library root is `D:\Novel\novel-rag` by default:

```text
novel-rag/
  registry/stories.yaml                 registered story identities
  shared/                                reusable system rules/specs/templates
  shared.db                              shared search index
  stories/<story_id>/                   one physical story boundary
    canon/ history/ outline/
    character-state/ world-state/ feedback/
    registry/ system-overrides/
    runtime/                             attempts and checkpoints (not canon)
  index/stories/<story_id>.db            current-story search index
```

The story tree, runtime receipts/evidence, SQLite indexes, migration backups,
and `registry/stories.yaml` are operator-local production state. They stay on
disk for local execution but are ignored by Git; `shared/`, `registry/layout.yaml`,
`registry/migration-v2.yaml`, and deterministic fixtures are the tracked
bootstrap/template boundary.

Normal retrieval opens only `shared.db` (when requested) and the current
`index/stories/<story_id>.db`.  Filesystem and SQLite validators require the
same `story_id`/`timeline_id`, reject unregistered identities, and prevent
shared documents from becoming story canon.  No name-based fallback may read
another story database.

Outline and runtime artifacts are scoped to the current story.  Runtime
artifacts are evidence for resume/retry and are never silently promoted into
the durable story document tree.

## Contract and extension rules

1. Read the Python contract/validator and active structured spec before
   editing a prompt, middleware DTO, or document.
2. Keep one authority for fields, enums, budgets, hashes, and transition
   legality; do not copy a second schema into a prompt or README.
3. Add a focused deterministic regression for a new boundary or bug, then run
   the relevant foundation suite.  Real-model E2E is reserved for new semantic
   contracts, executors, Runtime stages, or production boundaries.
4. Preserve raw attempts, hashes, and provenance.  Never overwrite an older
   attempt or resume from the wrong stage.
5. Stop at `STOP_BEFORE_REVISION` and `AWAITING_USER_APPROVAL`; continue only
   with the required authorization or exact approval hash.

The governing invariant is:

```text
Runtime controls lifecycle.
Codex supplies semantic intelligence inside a supplied contract.
Validators enforce machine contracts.
Approval binds the exact artifact.
Canonical Writeback owns production mutation.
```
