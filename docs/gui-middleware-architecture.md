# GUI Middleware Architecture v1.0

```text
GUI
  -> future transport adapter
    -> GuiApplicationService
       |- GuiQueryService
       |- GuiCommandGateway
       |- ScopeGuard
       |- capability/presentation projection
       |- Core snapshot conflict guard
       |- EventBridge
       `- DeveloperDiagnostics (explicit, read-only)
          -> RuntimeService / Registry / Canonical Writeback
```

Runtime remains the only lifecycle authority. The new Core query helpers expose capabilities, a deterministic snapshot and chapter-level active-task resolution; they do not add transitions or change command behavior.

The bookshelf never opens story databases. After selecting a story, every operation is explicitly scoped to `story_id + timeline_id`, and task/artifact ownership is verified. GUI callers submit logical IDs and opaque references, never paths.

No GUI database, HTTP server, WebSocket server, SSE endpoint or framework-specific type is part of this foundation. Command receipts live outside production data and contain only request-deduplication state. Published summaries are optional and disposable.

Developer diagnostics are lazy and require construction with `developer_mode=True`. They expose no force transition, validator bypass, artifact edit, state mutation or force writeback operation.

