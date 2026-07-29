# Repository Cleanup Dry Run

## Result

READY

The repository root is `D:\Novel`. Inventory and reference analysis are complete. The current worktree already contains extensive user changes, including protected production files; those exact bytes form the cleanup-before baseline and will not be reverted, repaired, or normalized.

## Planned Classification

| Class | Tracked files (estimate) | Bytes (estimate) | Treatment |
|---|---:|---:|---|
| KEEP | 1,533 | 56,589,736 | Preserve |
| ARCHIVE | 3,680 | 87,247,946 | Package historical runtime/design evidence; move superseded inventory |
| DELETE | 126,126 | 656,610,865 | Generated basetemps and caches only |
| REVIEW | 539 | 7,004,826 | No action |

Estimated tracked size before cleanup: 807,453,373 bytes. Estimated retained tracked material excluding compressed archive outputs: 63,594,562 bytes. Untracked generated test workspaces add to the actual reduction.

## Evidence

- Python, filesystem, pytest, Markdown, YAML, registry, script, and CLI references were searched.
- Active code refers to `.test-tmp` and `.planning-pipeline-temp` only as regenerated base directories; no historical content is consumed.
- No active file refers to a concrete `tests/runtime/e2e-20260727*` or `tests/runtime/e2e-20260728*` evidence path.
- Seven old Goal documents and `project-tree.txt` were already root-deleted before cleanup; their baseline Git blobs will be preserved in a design-history archive without restoring the root copies.
- Compact regression tests and `tests/fixtures/` remain in place for Judgment, Generator, Rendering, Audit, Revision, Runtime, approval, Writeback, rollback, idempotency, indexing, and cross-story isolation failures.
- All recorded approved legacy drafts are migrated, but every source under `outputs/` remains byte-for-byte protected in this goal.
- `backups/` receives no deletion.

## Production Guard

`production-manifest-before.yaml` contains 900 entries and digest `f9e698a3c12a99888e202b129d8b7226eda6e5578feb259dff94cddec672e798`. The after manifest must match by path, kind, size, and SHA-256. The known `judgment-global-v1.1` production registry issue is reported and intentionally untouched.

## Dry-run Mutation Count

- deletions: 0
- moves: 0
- production mutations: 0

Execution may proceed only with the literal roots listed in `cleanup-plan.yaml`. Unknown scripts, `.writing-deps`, `111.py`, `add/`, backups, production data, active specs, and human-authored outputs receive no cleanup action.
