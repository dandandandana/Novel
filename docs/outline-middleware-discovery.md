# Outline Middleware Core Discovery

## Repository evidence

`codebase-recon` found only three commits (2026-07-27 through 2026-07-30), one current author, no bug-fix magnets, no emergency/revert history, and no high-risk overlap. Git history is therefore too shallow to define architecture; current Python contracts, validators, CLI behavior, and deterministic tests are authoritative.

## Discovery matrix

| # | Question | Classification | Evidence / conclusion |
|---|---|---|---|
| 1 | Supported input formats | EXISTING | `parse_outline_source()` accepts YAML/YML, Markdown, and TXT with strict UTF-8. YAML supports multiple documents; Markdown/TXT support natural text and explicit `:::outline` blocks. |
| 2 | Supported levels | EXISTING | `OUTLINE_LEVELS`: `series`, `volume`, `chapter`, `scene`. |
| 3 | Coordinate representation | EXISTING | Normalized metadata carries `story_id`, `timeline_id`, `outline_level`, optional `volume/chapter/scene`, and `outline_id`; `document_key` binds the complete coordinate. |
| 4 | Current target resolution | EXISTING | `layout.outline_document_path()` is the only canonical active-path resolver; alternate timelines are nested under `outline/timelines/<timeline_id>`. |
| 5 | Validators | EXISTING | `validate_document`, `validate_outline_document(s)`, `validate_outline_storage_path`, and `validate_outline_version_relations` enforce schema, coordinate, scope, override, storage, and supersedes rules. |
| 6 | Replace representation | EXISTING | `plan_outline_import(..., replace=True)` produces a `replace` action only for an occupied same-key target with changed `source_hash`; replacement is never implicit. |
| 7 | New-version representation | EXISTING | `new_version=<version>` requests an exact version; otherwise explicit replace auto-increments the current numeric version. |
| 8 | Superseded versions | EXISTING | Core moves the old active file to `deprecated/`, marks it `deprecated`, records `supersedes`, changes document identity, and updates the story version-map family. |
| 9 | `plan_outline_import()` result | EXISTING | `OutlineImportPlan(story_id, timeline_id, actions, version_map, version_map_path)`; each action owns status, resolved target, normalized document, optional existing document, and archive target. Physical paths are Core-internal. |
| 10 | `import_outline_documents()` input | EXISTING | Library root, index root, normalized document batch, and `dry_run/replace/new_version`; it always replans through `plan_outline_import()`. |
| 11 | Transactional operations | EXISTING | Changed Outline files, deprecated archive, story version-map, and target story SQLite index are staged/installed as one Core transaction. |
| 12 | Rollback | EXISTING | Core tracks temp files, installed targets, moved archives, version-map backup, DB backup, and created directories; failure restores in reverse and removes residue. |
| 13 | Index update | EXISTING | Core rebuilds a temporary target-story DB from valid documents, atomically replaces it, and verifies exact active outline retrieval by `document_key`. Shared and other-story indexes are not opened. |
| 14 | Dependency/version guards | PARTIAL | Planning reads the current target and version-map and rejects occupied/archive conflicts, but does not expose stable dependency hashes or a GUI confirmation token. Middleware must bind hashes around the Core plan and replan before confirmation without becoming version authority. |
| 15 | CLI compatibility | EXISTING | `novel-rag outline import` keeps path-based source parsing plus `--dry-run`, `--replace`, and `--new-version`; validate/stack/resolve behavior must remain unchanged. |
| 16 | Existing test proof | EXISTING | Parser/schema/import/retrieval/resolver tests cover four levels, multi-document batches, idempotency, explicit replace/new version, dry-run, all-or-none failure, rollback, target-only index mutation, storage guards, exact retrieval, and isolation. |
| 17 | GUI/product-only gap | MISSING | No UploadReceipt consumer, editable proposal lifecycle, invalidation, safe preview/diff, snapshot/plan/document hash confirmation, product capabilities, or GUI routes exist. |

## Phase A conclusion

No stop condition is present. The required layer can remain a product interaction adapter: Shared Upload owns received bytes, the new Outline Middleware owns proposal/preview interaction, and existing Outline Core remains the sole planner, version/storage transaction, rollback, and index authority.
