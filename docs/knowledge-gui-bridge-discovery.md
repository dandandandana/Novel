# Knowledge GUI Transport Bridge Discovery

| # | Question | Classification | Evidence / conclusion |
|---|---|---|---|
| 1 | Existing commands | EXISTING | `create_upload`, `analyze_import`, `update_proposal`, `validate_proposal`, `confirm_reference_import`, `approve_knowledge_publish`, and `cancel_import`. `retry_verification` is not implemented and is NOT_APPLICABLE for this bridge. |
| 2 | Existing queries | EXISTING | Snapshot, proposal, preview, publish result, import list, document library, and document detail. |
| 3 | Stable contracts | EXISTING | `KnowledgeScope`, `KnowledgeState`, snapshot token, proposal/plan/document hashes, exact approval, capabilities, and structured `KnowledgeError`. |
| 4 | Shared Upload delegation | EXISTING | `KnowledgeService.create_upload()` delegates to `UploadIntakeService` with `knowledge_import` and preserves the compatibility receipt. |
| 5 | Commands missing from GUI API | MISSING | All existing Knowledge commands are currently unexposed by `gui_api/server.py`. |
| 6 | Queries missing from GUI API | MISSING | All existing Knowledge queries are currently unexposed. |
| 7 | Error serialization | PARTIAL | `KnowledgeError.as_dict()` is structured, but GUI API has no Knowledge handler and must filter developer/path details. |
| 8 | Existing API pattern | EXISTING | Thin route matching delegates to Project/Writing application boundaries; logical IDs are validated and local session/origin checks protect mutations. |
| 9 | Hidden client fields | EXISTING | Physical paths, database/journal/temp paths, SQLite details, raw prompt, model internals, and traceback stay out of normal responses. Middleware presenters already hide source files except explicit developer detail. |
| 10 | Transport-specific Middleware contracts | NOT_APPLICABLE | Existing Knowledge Middleware accepts domain values and executor callbacks but has no HTTP assumptions. The GUI composition root supplies the configured proposal executor. |

## Phase B conclusion

The bridge requires only composition and routes. It must not add a Knowledge service, lifecycle, planner, publish transaction, approval interpretation, upload storage, or API-side capability matrix.
