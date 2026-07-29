# Knowledge Core Contract Discovery

## Scope and repository evidence

Project root is `D:\Novel`. Discovery used the current implementation, registries,
tests, `skills/add_rag.md`, and `skills/update.md`. Git history contains one commit
(2026-07-27), so historical hotspot evidence is not statistically useful; current
contracts and tests are the primary authority.

## Current contracts

| # | Question | Classification | Evidence / conclusion |
|---|---|---|---|
| 1 | Current add_rag entry point | PARTIAL | `skills/add_rag.md` specifies the engineering workflow; imports are one-off scripts. There is no Knowledge Service or add-rag CLI command. |
| 2 | Current update entry point | PARTIAL | `skills/update.md` describes state updates. Outline has `outline-import`; chapter updates use the Writing Runtime writeback transaction. No generic document update service exists. |
| 3 | Document types | EXISTING | `config.DOCUMENT_TYPES` defines canon, history, outline, character/world state, rule, judgment/generator/audit spec, style material, feedback, registry, and runtime artifact. |
| 4 | document_type validation | EXISTING | `documents.validate_document` checks the Python enum plus type-specific metadata/body rules. |
| 5 | Physical slots | EXISTING | Story slots are declared by `layout.STORY_DATA_DIRS`; shared system slots by `SYSTEM_DIRS`; story system modules use `system-overrides`. |
| 6 | Reference support | MISSING | No `reference` type, physical slot, template, registry behavior, or precedence rule exists. |
| 7 | Layout declaration | EXISTING | `layout.py` is the path authority; `registry/layout.yaml` declares layout v2. |
| 8 | Story ownership | EXISTING | Physical path classification must match metadata and the global story registry. Story IDs are path-safe validated identifiers. |
| 9 | Timeline ownership | EXISTING | `service.load_valid_documents` checks story/timeline pairs from each story registry. |
| 10 | Shared scope | EXISTING | Shared is `__shared__/global`; only system document types are currently legal there. |
| 11 | Indexing | EXISTING | YAML documents are loaded, validated, chunked, and written to isolated FTS5 SQLite indexes. |
| 12 | Incremental vs rebuild | PARTIAL | Core index writes are full-partition rebuilds. The CLI rebuilds shared and every registered story. |
| 13 | Transactional index mutation | PARTIAL | SQLite rebuild is transactional inside a DB; Outline import builds a temporary story DB and atomically swaps it. Generic rebuild mutates DBs in place. |
| 14 | Index rollback | PARTIAL | Outline import backs up and restores the target story DB. Chapter Writeback journals the index as the final operation. Generic CLI rebuild has no multi-index rollback. |
| 15 | Current version | EXISTING | `registry/version-map.yaml` maps a stable `document_family` to `current`; the document metadata holds `version`. |
| 16 | supersedes/version-map | EXISTING | Current ID and superseded IDs are stored in version maps; validators require current to resolve within scope. Type-specific relation checks exist for Outline/Generator/Audit. |
| 17 | Status enum | EXISTING | active, canon, draft, deprecated, alternate, archived, runtime. Default retrieval is active/canon. |
| 18 | Duplicate detection | PARTIAL | Global validation rejects duplicate `document_id`; Outline detects same source hash and occupied document key. No generic duplicate classifier exists. |
| 19 | Document hashes | PARTIAL | Outline stores `source_hash`; writeback supplies stable SHA-256 helpers. Generic documents do not expose a canonical content hash contract. |
| 20 | Canonical paths | PARTIAL | Layout owns story/shared roots and Outline owns coordinate paths. Other document types have no generic destination planner. |
| 21 | Registry mutation | PARTIAL | Outline import transactionally updates story version-map. Existing scripts mutate registries directly. No generic registry service exists. |
| 22 | Formally indexed paths | EXISTING | Loader enumerates shared system slots, story data slots, and story system-overrides only. |
| 23 | Runtime exclusions | EXISTING | Runtime is absent from formal loader traversal and default indexes. |
| 24 | Temporary artifact non-indexability | EXISTING | Story runtime paths are outside every loader slot. A quarantine under runtime can inherit this guarantee. |
| 25 | Import transaction primitive | PARTIAL | Outline has a focused import transaction; it is not a generic Knowledge transaction. |
| 26 | Writeback primitive reuse | PARTIAL | Hashing, exact binding, atomic writes, CAS, journals, rollback, recovery, and manifest verification are reusable concepts/helpers. Chapter-specific plan semantics must not be reused. |
| 27 | Production manifest tooling | PARTIAL | `writeback.production_manifest` covers one story and its story index. Shared production needs a Knowledge-specific manifest projection. |
| 28 | Retrieval verification | PARTIAL | Exact document filtering, semantic search, retrieval regression scripts, and writeback index verification exist. No batch Knowledge verification report exists. |
| 29 | Isolation tests | EXISTING | Index, runtime isolation, multi-story verification, outline retrieval, and writeback tests cover core isolation boundaries. |
| 30 | Required Core changes | PARTIAL | Add formal story `reference`; introduce scoped index build/swap; add Knowledge-specific contracts, planner, lifecycle, transaction, verification, and middleware. Writing Runtime and chapter Writeback semantics need no change. |

## Recon risk notes

- Repository history is a single bulk commit; no meaningful hotspot/bug-magnet
  intersection or momentum trend can be inferred.
- Highest-risk current interfaces for this goal are `documents.py`, `service.py`,
  `layout.py`, and `index.py` because Reference crosses all four.
- The safest precedent is the Outline import transaction, not the global CLI index
  rebuild.

## Discovery Gate decision

Proceed. A scoped Reference extension is compatible with layout v2, and a
target-scope temporary-index swap can be added without changing retrieval
precedence for existing types or opening other story databases. Knowledge import
will be a separate lifecycle and transaction; Writing Runtime remains unchanged.

