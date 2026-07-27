# Codex Self-Run E2E Acceptance

## 总体结果
- status: REAL_PLANNING_FAIL
- run_id: 20260727-real-02
- real_executor: `novel_rag.codex_executor.CodexStageExecutor` / `codex-cli-real` / `gpt-5.6-sol` / `high`
- test_story: codex-e2e-fixture（隔离 test root）
- coordinate: main / volume 4 / chapter 18 / scene null

## Foundation 门禁
- Outline: PASS；10 个 verifier 场景通过，series + volume + chapter 精确 Stack，scene 缺失合法，三个 marker 保留在 source trace。
- Planning: PASS（结构 Foundation）；14 个 verifier 场景与 CLI smoke 通过。
- Generator: PASS（结构 Foundation）；21 个 verifier 场景通过。
- Audit: PASS（结构 Foundation）；23 个 verifier 场景通过。

## Structural Fake 回归
- command: `python scripts/run_codex_self_e2e.py --run-id 20260727-real-02 --real --model gpt-5.6-sol --reasoning-effort high --stage-timeout 900`
- result: PASS；fake Ruler → Judgment → Skeleton → Rendering → Audit 全链通过全部 runtime validators，并停在 `STOP_BEFORE_REVISION`。

## Real Planning
- Ruler: PASS；真实子 Codex 原生输出 `outline_binding`，现有 validator 通过后才启动 Judgment。
- Judgment: FAIL；真实子 Codex 返回十条 coverage，但将 `outline_coverage` 输出为 list，validator 要求带计数和 `nodes` 的 mapping。
- node coverage: Ruler 10/10；Judgment 原始响应含 10 条，但因容器结构不合法，不能记为 validated coverage。
- node 7: 原始 Judgment 响应为 A，明确“部分揭示／最低必要信息／保留最终计划与世界重塑结果”；未通过整份 plan validator，不能进入 Generator。
- node 8: 原始 Judgment 响应为唯一 S + expand；未通过整份 plan validator。
- merge/compress: 原始响应同时包含 merge 与 compress；另含 validator 不接受的 `complete` disposition/treatment。
- scene outline missing: true；未持久化 scene Outline，原始 Judgment 动态生成 5 个 runtime scenes。

## Real Generator
- skeleton: NOT RUN（Judgment gate 阻止）
- rendering: NOT RUN
- B compression: NOT EVALUATED
- C exclusion: NOT EVALUATED
- S/A authorization: NOT EVALUATED
- unauthorized additions: NOT EVALUATED

## Real Audit
- result: NOT RUN（Generator 未获准启动）
- highest severity: n/a
- mandatory dimensions: NOT RUN
- evidence completeness: NOT EVALUATED
- release_allowed: false / unavailable
- revision order: NOT EVALUATED
- STOP_BEFORE_REVISION: 真实链未到达；structural fake 已到达。

## 产物
- runtime bundle: `D:\Novel\tests\runtime\e2e-20260727-real-02`
- skeleton: 真实产物未生成；fake 证据位于 `logs/fake-runtime/skeleton-draft.md`
- rendered: 真实产物未生成；fake 证据位于 `logs/fake-runtime/rendered-draft.md`
- audit report: 真实产物未生成；fake 证据位于 `logs/fake-runtime/audit-report.yaml`
- revision plan: 真实产物未生成；fake 证据位于 `logs/fake-runtime/revision-plan.yaml`
- real Ruler raw response: `logs/codex/01-ruler-79417618/last-message.json`
- real Judgment raw response: `logs/codex/02-judgment-d64c21ff/last-message.json`

## 生产资料保护
- before manifest: `production-manifest-before.yaml`
- after manifest: `production-manifest-after.yaml`
- diff: NO CHANGES；added/removed/changed 均为空，最终安全复核后仍一致。

## 测试结果
- unit: PASS，185 passed in 219.44s。
- retrieval: PASS，46 cases / 0 failures。
- isolation: PASS，Outline / Planning / Generator / Audit 全维度通过，cross-story leaks = 0。
- workspace: PASS；全量 workspace guards、Foundation verifier 与 production manifest 共同验证。
- runtime not indexed: PASS；隔离 `shared.db` 与 story DB 的 runtime status/type/path 计数均为 0。

## 实现修复
- 新增真实 Codex CLI executor adapter：ephemeral、read-only、high reasoning，fake 与 real 明确分离。
- 补齐 Outline Stack / resolved contract 对原始 `source_file` 的 provenance 传递。
- 补齐 Planning 真实传输合同中的 `outline_binding` 与 validator 必需根字段；Ruler 第二轮真实输出已通过。
- provider-neutral 开放对象 schema 不再错误冒充 OpenAI strict schema；最终结构仍由项目 validators 裁定。

## 内容问题
- 无法评估。真实 Generator 和真实 Audit 均未运行，不得把 fake 正文或父级观察冒充内容审计。

## 未解决问题
- `generation_plan.outline_coverage` 的真实输出协议与 validator 仍未闭合：模型输出 list，validator 要求 mapping；原始响应还使用了非法 `complete` disposition/treatment。
- 已达到规范允许的两轮实现修复上限，因此未进行第三轮修复或模型重试。
- 旧 `verify_planning_pipeline.py` 的生产坐标第 15 项仍报告 `missing_series_volume_chapter_outline + no_real_stage_executor`；本次真实适配器仅通过隔离 service 注入，尚未接入生产 CLI。
