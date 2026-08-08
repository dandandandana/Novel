# Project Lifecycle Core Discovery

Date: 2026-07-30. Scope: `D:\Novel`. Historical evidence is only three commits deep, so current contracts and tests are the primary authority.

| # | Question | Finding | Class |
|---:|---|---|---|
| 1 | What does `create_story()` create? | Story data directories, outline subdirectories, system override directories, five story registries, retrieval tests, and one global catalog row. | EXISTING |
| 2 | What is mutated? | Only `stories/<story_id>` and `registry/stories.yaml`; prior implementation used non-atomic YAML writes. | PARTIAL |
| 3 | Registry entries? | Timeline, inherited module-map entries, empty aliases/version/variant registries, and global story metadata. | EXISTING |
| 4 | Initial timeline? | A row in story-local `registry/timelines.yaml`, owned by the new story. | EXISTING |
| 5 | Default timeline ID? | `main`. | EXISTING |
| 6 | Story ID source? | Caller-provided; Core does not derive slugs. Foundation keeps this policy. | EXISTING |
| 7 | Collision detection? | Existing story directory and global catalog are checked before creation. | EXISTING |
| 8 | Story validation? | `layout.validate_story_id`, Registry row validation, ownership validation, and unregistered-directory detection. | EXISTING |
| 9 | `story.db` creation? | Not performed by Scaffold. | MISSING |
| 10 | Empty or populated index? | A new empty story has no documents; an empty isolated SQLite schema is correct. | MISSING |
| 11 | Rollback? | None in `create_story()`. | MISSING |
| 12 | Halfway failure? | Can leave an unregistered partial story directory; a post-registration failure can expose an incomplete project. | PARTIAL |
| 13 | Safe retry? | No; the existing directory check rejects partial creation. | MISSING |
| 14 | Overwrite behavior? | Refuses an existing story root/catalog ID; individual YAML writes formerly replaced their target. | PARTIAL |
| 15 | Naturally idempotent operations? | Read-only evidence inspection and READY verification. | PARTIAL |
| 16 | Non-idempotent operations? | Scaffold creation and global catalog append. | EXISTING |
| 17 | `shared.db` involvement? | Search may query it, but creation does not need to rebuild or mutate it. | EXISTING |
| 18 | Shared mutation? | Scaffold only reads shared module defaults. | EXISTING |
| 19 | Bookshelf discovery? | Direct read of global `registry/stories.yaml`, plus disposable summaries. | EXISTING |
| 20 | Can incomplete appear? | Yes, after catalog registration and before index/verification. | PARTIAL |
| 21 | Existing metadata? | ID, title, active status, primary timeline, chapter coordinate, language, and logical storage path. | EXISTING |
| 22 | Initialization receipt? | No project-specific durable receipt. | MISSING |
| 23 | Reusable journal primitive? | Writing Runtime has its own lifecycle storage, but coupling project creation to it would violate the boundary. Atomic replace patterns are reusable. | N/A |
| 24 | Production manifest tooling? | Writeback has scoped manifest concepts, but no project-lifecycle before/after report. | PARTIAL |
| 25 | Backward compatibility? | Caller-provided IDs, catalog row format, story/timeline ownership, directory layout, index partitioning, CLI Scaffold behavior, and legacy bookshelf rows. | EXISTING |

## Stop-condition decision

No stop condition is triggered. The implementation does not change identity semantics, timeline ownership, global Registry format, index isolation, Production Writeback, or Writing Runtime. The required additions are a lifecycle coordinator, durable receipt, isolated empty story index, readiness verification, and GUI-safe adapters.
