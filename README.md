# Novel RAG

Novel RAG is a metadata-first long-form fiction workspace.  Shared rules and
semantic specifications are reusable, while every story keeps its own canon,
outline, state, runtime evidence, and search index.

## Architecture at a glance

```text
Vue GUI (gui/)
  -> loopback HTTP API (novel_rag/gui_api/server.py)
  -> GUI application/middleware services
       Project | Knowledge | Outline | Proposal | Upload | Editor
  -> RuntimeService / RuntimeOrchestrator
       Ruler -> Judgment -> Skeleton -> Rendering -> Audit
       -> STOP_BEFORE_REVISION -> authorized Reviser -> Re-Audit
       -> exact approval -> Canonical Writeback
```

The GUI API is local-only (`127.0.0.1`/`localhost`/`::1`) and requires the
server session cookie.  Transport code validates wire contracts and scopes;
application services translate user intent but do not own Runtime transitions.
See [novel-rag/ARCHITECTURE.md](novel-rag/ARCHITECTURE.md) for the layer and
data-boundary contract.

## Repository layout

```text
gui/                         Vue application and generated build output
novel_rag/                   Python source, CLI, services, validators
novel-rag/shared/            cross-story rules/specs/templates
novel-rag/stories/<story>/   local-only story canon, outline, state, runtime
novel-rag/index/             local-only shared/story SQLite indexes
tests/                       deterministic regression and contract tests
```

`novel-rag/index/shared.db` may be combined with the current story database for a
query.  A normal query never opens another story database.  Every imported
document carries `story_id`, `timeline_id`, provenance, and a physical path;
cross-story names are not an isolation mechanism.

Story content, runtime receipts/evidence, SQLite indexes, backups, and the
production `novel-rag/registry/stories.yaml` are local-only state. They remain
on disk for the operator but are ignored by Git. To bootstrap a new checkout,
copy [novel-rag/registry/stories.example.yaml](novel-rag/registry/stories.example.yaml)
to `novel-rag/registry/stories.yaml`, then create a story with
`novel-rag create-story <story_id> --title "..."`.

## Quick start

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
novel-rag validate
novel-rag index
novel-rag search "关键词" --story <story_id> --timeline <timeline_id>
```

Create an isolated story with `novel-rag create-story <story_id> --title
"..."`, then validate and index it before retrieval.  Outline import and
planning are available through `novel-rag outline ...` and `novel-rag
planning ...`; Runtime operations are under `novel-rag runtime ...`.

To serve the built GUI locally:

```powershell
python -m novel_rag.gui_api.server --static-root gui/dist
```

The server must stay bound to loopback.  Proposal provider settings are
session-memory only; API keys are never returned to the browser or persisted
by the GUI service.

## Lifecycle and write safety

- Runtime owns stage order, legal transitions, checkpoints, retries, locks,
  attempt isolation, artifact hashes, and terminal states.
- Validators are the machine-contract authority.  Python schemas and active
  structured specs define fields, enums, budgets, and allowed transitions;
  documentation is explanatory and must not redefine them.
- Ruler resolves authoritative rules and conflicts.  Judgment produces a
  validated generation plan.  Skeleton covers causality and node coverage;
  Rendering expresses the validated plan without re-judging it.
- Audit reports issues and builds a revision plan; it does not edit prose.
  Reviser runs only user-authorized action IDs, followed by Re-Audit.
- `STOP_BEFORE_REVISION` requires explicit revision authorization.  The flow
  stops at `AWAITING_USER_APPROVAL` until the user approves the exact active
  draft SHA-256.
- Only Canonical Writeback may mutate production story files.  It validates
  approval and state delta, performs dry-run/CAS/journal/rollback, commits in
  order, and updates the story index last.  Semantic executors never write
  canon, history, state, or indexes directly.

## Verification

Use focused deterministic checks first, then the relevant foundation suite.
On Windows, keep pytest's temporary tree under the workspace so the strict
Outline path authority can validate it:

```powershell
pytest -q --basetemp .test-tmp\focused tests/test_gui_api.py tests/test_gui_middleware_foundation.py
pytest -q --basetemp .test-tmp\runtime tests/test_runtime_pipeline.py tests/test_runtime_writeback_boundary.py
pytest -q --basetemp .test-tmp\domain tests/test_outline_middleware.py tests/test_knowledge_foundation.py
pytest -q --basetemp .test-tmp\contracts tests/test_gui_contract_generation.py
Push-Location gui
npm run test
npm run typecheck
Pop-Location
```

Real-provider and real-model E2E runs are not ordinary regression tests.  Run
them only when adding or changing a semantic contract, executor, Runtime stage,
or production boundary.

## Cleanup policy

Generated pytest basetemps, Playwright captures, GUI build output, caches, and
local logs are disposable. Keep deterministic fixtures and migration inputs;
production story/index data and runtime evidence stay on disk but are never
staged. Inventory and search references before deleting anything.

## Further reading

- [Architecture and boundaries](novel-rag/ARCHITECTURE.md)
- [Runtime workflow](novel-rag/WORKFLOW.md)
- [Repository policy](AGENTS.md)
