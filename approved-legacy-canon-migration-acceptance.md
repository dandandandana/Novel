# Approved Legacy Canon Migration Acceptance

## Result

PASS

All six approved legacy drafts have an exact verified disposition. Chapters 15-17 were already canonical with exact prose. The user explicitly approved the displayed paths and SHA-256 values for chapters 18-20, and those three READY drafts were migrated in chapter order through the existing Canonical Writeback Foundation. Every commit passed CAS, index-last, transaction-journal, rollback-readiness, and post-commit verification.

## Inventory

- approved drafts: 6
- ready: 3 (all executed)
- already migrated: 3
- blocked: 0
- remaining ready: 0
- inventory: `D:\Novel\approved-legacy-migration-plan.yaml`
- state-delta specification: `D:\Novel\approved-legacy-state-deltas.yaml`

Approval for chapters 18-20 is bound to Codex task `019fad0a-f473-70f2-8c01-f3b53416298d`, user message `msg_019fad2b-fabf-7503-ae4a-fc2acf31c075`, timestamp `2026-07-29T09:19:28.447Z`: “确认了，可以回写”. The immediately preceding acceptance table displayed each source path and exact SHA-256. All three source hashes were recomputed immediately before execution and matched.

## Migrated

| draft | story | timeline | target | approved hash | canonical hash | transaction |
|---|---|---|---|---|---|---|
| `outputs/第四卷_第18章_续写.txt` | overturned-world-fujimaru | main | `stories/overturned-world-fujimaru/history/volume-04/chapter-018.yaml` | `5521bcdbe2f05bcb4b0bb0c1eec3c4192d2afead6117ecc160119cc88d1a96a9` | same | `writeback-f3855773b890ff11abe2752a` |
| `outputs/第四卷_第19章_续写.txt` | overturned-world-fujimaru | main | `stories/overturned-world-fujimaru/history/volume-04/chapter-019.yaml` | `26fe72203d94e37c1371bebd70ac1acff65c591d423aff93db5578b4d81d91be` | same | `writeback-63110bee7277bf394938f2f4` |
| `outputs/第四卷_第20章_续写.txt` | overturned-world-fujimaru | main | `stories/overturned-world-fujimaru/history/volume-04/chapter-020.yaml` | `822f9f73190665abd4b72bfedc391d7e1c9f74d110fbe0ae2b2aede5cfd24f21` | same | `writeback-5e5c277926c9de207bee316a` |

Chapter 20 received the approved Canon correction `overturned-world-fujimaru-main-v04-c020-return-correction-001`: only Fujimaru Ritsuka, Mash Kyrielight, Kotomine Shirou, and Gilgamesh returned to Chaldea. Sengo Muramasa and Qihuang did not enter the recovery coordinates; their later whereabouts remain unknown. The original transaction `writeback-8bffdaf861c028c15bf0ab7c` is retained as superseded history.

Already migrated before this execution:

| draft | target | approved/canonical hash | transaction |
|---|---|---|---|
| `outputs/第四卷_第15章_重写.txt` | `history/volume-04/chapter-015/` | `21adcffc9cbc4599bd6a641304b34bbb84851175a5a9ec02e050e678d5c38ace` | historical-pre-foundation-writeback |
| `outputs/第四卷_第16章_重写.txt` | `history/volume-04/chapter-016/` | `85683aa408f14600a0699904ed6e2a4610275553ba2de7406564655fa1dad204` | historical-pre-foundation-writeback |
| `outputs/第四卷_第17章_重写.txt` | `history/volume-04/chapter-017/` | `35d6a8b706c41a3a5056f7c52b6d84c600a78d5cd52256c87b9f7329ea1e6cbf` | historical-pre-foundation-writeback |

Each new migration has its own `legacy-writeback-preview.yaml`, approval artifact, State Delta proposal/validation, writeback plan, transaction journal, post-commit verification, and `legacy-migration-record.yaml` under `novel-rag/runtime/legacy-migrations/<migration_id>/`.

## State

- history additions: 3 canonical chapter documents
- character changes: 12 deduplicated Current State after-images at chapter 20
- world changes: 1 Current World State after-image at chapter 20
- outline changes: 0

Chapters 18 and 19 committed History only. Their transient current states were deliberately not written because chapter 20 immediately supersedes them in the same contiguous migration. Chapter 20 derives the final Current State only from the approved chapter prose and updates the returning party, Yang Zhuo's explicitly unconfirmed signal-loss state, the characters left across the boundary, the terminal device, Shenqi Hui, and the repaired world. No production outline document exists for these chapters, so no outline completion was invented.

## Verification

- production diff: 3 History creates; 11 Character State updates; 1 Character State create; 1 World State update; the isolated story index updated last in each of 3 transactions
- production operations: 19 across 3 transactions
- unexpected changes: 0
- final production manifest: `1e364988d0479c44a655bc4adbfe55b0d4def481d085422e822637ae64f47cbe`
- retrieval: 49 fixed cases, 0 failures; chapters 18, 19, and 20 each have one exact story/timeline/canon index row
- current story index documents: 596
- duplicate document IDs: 0
- cross-story leaks: 0
- tests: 12 passed (`tests/test_legacy_migration.py` plus `tests/test_writeback_foundation.py`)
- repository validation: 640 valid documents and 1 unchanged pre-existing issue

The unchanged issue is `stories/overturned-world-fujimaru/registry/module-map.yaml`: `judgment-global-v1.1` is deprecated but remains named by `active_versions`. It existed before migration, was not introduced or modified by these transactions, and was excluded from their authorized production scope. The Foundation now rejects newly introduced validation issues while allowing an identical baseline issue, preventing an unrelated registry repair from being smuggled into chapter writeback.

## Idempotency

- already migrated on immediate rerun: 3
- model calls on rerun: 0
- production mutations on rerun: 0
- duplicate history: 0
- duplicate state: 0
- duplicate index: 0

The rerun verifies the migration record, approved source hash, every committed non-index target hash, canonical content hash, and exactly one index row before returning `already_migrated`.

## Safety

- approval exact-hash guard: passed for all 3 new migrations
- story/timeline/volume/chapter identity guard: passed
- target-path policy guard: passed
- production-before CAS: passed per transaction
- state CAS: passed for all 13 chapter-20 State Delta targets
- rollback-ready operations: all operations reversible; rollback and crash-recovery tests passed
- index-last: passed for all 3 transaction journals
- runtime artifacts indexed: 0
- source drafts deleted: 0
- source drafts moved or archived: 0
- undeclared production files modified: 0
- Generator/Audit/Reviser/Re-Audit reruns: 0

## Remaining

- blocked drafts: 0
- unresolved targets: 0
- remaining approved legacy writebacks: 0
- source cleanup: intentionally deferred; all source drafts remain in `D:\Novel\outputs`
