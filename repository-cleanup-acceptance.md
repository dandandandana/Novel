# Repository Cleanup Acceptance

## Result

PASS

Repository inventory, classification, dry-run, planned cleanup, deterministic regression, production-manifest comparison, archive verification, and final repository audit are complete. No real-model E2E, Reviser, Writeback, production-index rebuild, remote push, or repair of the known `judgment-global-v1.1` issue occurred.

## Before

- files: 131,878 tracked files at baseline commit `af86dfdfbf9e36be55380e1dbffda4bd99945867`
- directories: 91,857 tracked parent directories
- size: 807,453,373 tracked bytes
- worktree: already dirty; protected production, source, tests, output prose, and root-document changes were recorded as pre-existing and preserved
- note: the repository also contained untracked generated workspaces, so the tracked baseline understates the actual pre-cleanup live-tree size

## Cleanup

- deleted: 126,126 tracked generated cache/basetemp files (656,610,865 bytes), plus enumerated untracked generated test workspaces
- archived: 26 Runtime/Acceptance evidence directories into one verified ZIP; 7 historical Goal documents plus the historical full project tree into one verified ZIP; `repo-inventory.txt` moved to `docs/archive/engineering-history/`
- kept: current source, tests, 14 compact regression fixture files, workflow/instructions, active specs, all production material, all backups, all outputs, final Foundation reports, and current diagrams
- review: `.agents/`, `.codex/`, `.writing-deps/`, `111.py`, `add/`, and legacy/one-shot/unknown maintenance scripts received no destructive action
- staged changes: 0

## Major Removed

- cache: `.pytest_cache`, `__pycache__`, `.test-tmp`, `.planning-pipeline-temp`, `.outline-mvp-temp`, and enumerated `pytest-*` workspaces
- runtime evidence: complete historical `tests/runtime/e2e-*`, Runtime pressure, and Reviser acceptance trees removed from the live test tree after archive verification
- old reports: duplicate generated reports inside historical task trees removed from the live tree; retained inside the Runtime archive
- old goals: seven pre-existing root deletions preserved as root deletions, while their baseline blobs were recovered into the design-history archive
- old outputs: no human-authored or approved prose output deleted, moved, renamed, archived, merged, or reformatted

## Archives

- `backups/archive/engineering-history/runtime-evidence-20260727-20260729.zip`
  - entries: 11,937
  - size: 28,070,576 bytes
  - SHA-256: `8cfff95a7418388d9b21f8c7775ae70c6c59450c7e6caa1f81f08e26de76e43a`
  - ZIP integrity: PASS
- `backups/archive/design-history/codex-goals-and-project-tree-pre-cleanup.zip`
  - entries: 8
  - size: 571,772 bytes
  - SHA-256: `1171980db27fab817aa85e7c213afeaf2a6ad2a2a812d906202894ac6b38ca7d`
  - ZIP integrity: PASS

Neither archive is under `novel-rag/index/` or any production-index input path.

## Regression Assets

- kept fixtures: 14 files under `tests/fixtures/`, plus `tests/runtime/judgment-contract-facts.yaml` and active support modules
- archived real evidence: 11,937 Runtime/Acceptance archive entries
- missing references: 0 active references to removed concrete E2E/basetemp trees
- covered historical boundaries retained in deterministic tests: Judgment unknown fields; Generator coverage/compression/rendering growth; nested/outer Audit; mixed-severity revision plan; Runtime hash/retry/lock/recovery; Reviser authorization and unauthorized changes; Re-Audit; stale approval; Writeback CAS/rollback/idempotency/index-last; cross-story isolation

## Approved Legacy Drafts

- six recorded source drafts: present
- six source SHA-256 values: exact match to `approved-legacy-migration-plan.yaml`
- source deletions: 0
- source moves/archives/renames: 0
- pending migration candidates: 0 according to the existing migration acceptance; retention was still enforced conservatively

## Tests

- focused repository/layout: PASS, 67 tests
- runtime: PASS, 53 tests
- generator: PASS, 21 deterministic Foundation checks; real semantic generation intentionally not run
- audit: PASS, 23 deterministic Foundation checks; real semantic Audit intentionally not run
- reviser: PASS, 26 tests; no Reviser stage execution
- writeback: PASS, 12 tests including legacy migration guards; no production Writeback
- retrieval: PASS, 50 cases, 0 failures
- isolation: PASS, 0 cross-story leaks across retrieval, Outline, Planning, Generator, and Audit boundaries
- full regression: PASS, 351 tests in 780.06 seconds
- first full-regression attempt: external 10-minute tool timeout with no pytest failure result; superseded by the completed 351-test run above

## Production Safety

- canon: NO CHANGES
- history: NO CHANGES
- character state: NO CHANGES
- world state: NO CHANGES
- outline: NO CHANGES
- registry: NO CHANGES
- shared active specs/templates: NO CHANGES
- index: NO CHANGES
- manifest entries: 900 before / 900 after
- manifest before: `f9e698a3c12a99888e202b129d8b7226eda6e5578feb259dff94cddec672e798`
- manifest after: `f9e698a3c12a99888e202b129d8b7226eda6e5578feb259dff94cddec672e798`
- manifest diff: added 0, removed 0, changed 0 (`NO_CHANGES`)

The before manifest intentionally treats the pre-existing dirty production worktree as the cleanup baseline. Cleanup introduced no production delta.

## Git

- branch: `main`, tracking `origin/main`
- status: dirty by design; cleanup deletions coexist with extensive pre-existing user changes
- cleanup deletions: 129,798 tracked paths (126,126 generated test files, 3,671 archived Runtime evidence files, and `repo-inventory.txt` moved)
- pre-existing root deletions: 8 paths (seven Goal documents and `project-tree.txt`), retained in the worktree and preserved in the design-history ZIP
- staged changes: 0
- unexpected cleanup changes: 0
- remote push: not performed

## Repository After

- files: 2,874 live files outside `.git` at final measurement
- directories: 512 live directories outside `.git`
- size: 202,493,009 live bytes outside `.git`
- `tests/runtime/`: only `judgment-contract-facts.yaml` remains in the live tree
- current project tree and other generated outputs are local-only, ignored, and not part of the Git deliverable
- generated test/cache roots after final cleanup: none

The after size includes pre-existing untracked production/runtime implementation and reports, all protected outputs and backups, and the two new compressed history archives; it is therefore intentionally larger than a tracked-only projection.

## Known Pre-existing Issues

- `novel-rag/stories/overturned-world-fujimaru/registry/module-map.yaml` still references deprecated `judgment-global-v1.1` through `active_versions`.
- This issue was not repaired, normalized, or used to trigger a production-index rebuild.

## Remaining Review

- `.writing-deps/`: tracked dependency bundle; ownership/reproducibility decision required before any future cleanup
- `.agents/` and `.codex/`: empty local-tooling directories with unresolved ownership; retained
- `111.py`: unknown root script; retained
- `add/`: user input boundary; retained
- legacy/one-shot/unknown scripts listed in `repository-cleanup-inventory.yaml`: retained for possible data maintenance
- `backups/pre-multi-story-isolation-20260718-204215/`: retained locally but removed from Git tracking under the production-data policy
- existing non-cleanup source/production/test changes: require the user's normal Git review and commit decision

## Deliverables

- `repository-cleanup-inventory.yaml`
- `cleanup-plan.yaml`
- `repository-cleanup-dry-run.md`
- `production-manifest-before.yaml`
- `production-manifest-after.yaml`
- `production-manifest-diff.yaml`
- `repository-cleanup-acceptance.md`
- local generated outputs (ignored; not a repository deliverable)
