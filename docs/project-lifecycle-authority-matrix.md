# Project Lifecycle Authority Matrix

| Concern | Authority | Middleware role | Prohibited coupling |
|---|---|---|---|
| Lifecycle state and recovery | `ProjectLifecycleService` | Translate create/get/retry intent and present receipts | Middleware must not sequence Scaffold/Registry/Index |
| Story layout and catalog registration | Existing `scaffold.py` | None | No replacement Scaffold |
| Story/timeline identity and ownership | Existing layout/Registry contracts | Validate GUI input shape | No new identity semantics or cross-story lookup |
| Isolated index creation | Existing `rebuild_scope_index_atomically` | None | No shared or other-story rebuild |
| READY decision | Project lifecycle verification over Core evidence | Present capability/readiness | No optimistic UI READY |
| Bookshelf discovery | Global Registry plus lifecycle projection | Mark initializing/failed rows not openable | No story DB scan and no physical paths |
| Writing lifecycle | Existing Writing Runtime | Unchanged | Project creation cannot start generation |
| Canon mutation | Canonical Writeback | None | Project creation cannot write Production canon/history/state |
| Outline/Knowledge | Their future middleware/services | None in v0.1 | No upload/import bundled into create project |

The Project Lifecycle Service is a peer of Writing Runtime, not a state inside it and not an LLM orchestrator.
