---
name: codex-goal-judgment-output-contract-closure
description: 闭合真实 Codex Judgment 输出与 generation_plan validator 之间的协议；增加安全 canonicalization、一次受限 repair、回归测试，并从 Judgment 继续隔离 E2E 到 Generator 与 Audit。
mode: goal
workspace: D:\Novel
---

# Goal：Judgment Output Contract Closure

当前真实 E2E 已证明：

```text
Outline Foundation        PASS
Planning Foundation       PASS
Generator Foundation      PASS
Audit Foundation          PASS
Structural Fake E2E       PASS
Real Ruler                PASS
Real Judgment Semantics   基本正确
Real Judgment Contract    FAIL
```

已知失败：

```text
generation_plan.outline_coverage
模型输出：list
validator 需要：mapping + counts + nodes

disposition / treatment
模型输出：complete
validator：不接受
```

本任务只解决真实 Judgment 输出协议闭合，并在闭合后从 Judgment 阶段继续隔离 E2E：

```text
validated Ruler output
→ real Judgment
→ parse
→ safe canonicalization
→ validate
→ 最多一次 constrained repair
→ validate
→ Generator Skeleton
→ Generator Rendering
→ Audit
→ STOP_BEFORE_REVISION
```

不得借此放宽语义门禁，也不得把非法输出静默吞掉。

---

# 1. 当前复现基线

以现有失败 run 为复现依据：

```yaml
run_id: 20260727-real-02
status: REAL_PLANNING_FAIL
story_id: codex-e2e-fixture
timeline_id: main
volume: 4
chapter: 18
scene: null
executor:
  class: novel_rag.codex_executor.CodexStageExecutor
  transport: codex-cli-real
  model: gpt-5.6-sol
  reasoning_effort: high
```

已知证据：

```text
D:\Novel\tests\runtime\e2e-20260727-real-02\
D:\Novel\tests\runtime\e2e-20260727-real-02\logs\codex\01-ruler-*\last-message.json
D:\Novel\tests\runtime\e2e-20260727-real-02\logs\codex\02-judgment-*\last-message.json
```

真实情况：

- Ruler 已通过真实 validator。
- Judgment 原始响应含十条 coverage。
- 节点 7 为 A，并有最低必要信息释放约束。
- 节点 8 为唯一 S + expand。
- 原始响应有 merge 与 compress。
- 动态生成五个 runtime scenes。
- 因整个 generation_plan schema 不合法，Generator 未运行。
- 生产资料 manifest 无变化。

开始时必须确认这些证据路径实际存在；如果 run 目录命名有差异，以当前真实路径为准。

---

# 2. 唯一目标

实现一个明确的 Judgment 输出闭合边界：

```text
raw model response
→ lossless parse
→ preserve raw artifact
→ safe structural canonicalization
→ strict generation_plan validation
→ optional one-shot semantic repair
→ strict validation
→ validated generation_plan
```

闭合后真实流水线必须满足：

```text
模型理解正确但结构有等价差异
→ 可安全规范化

模型使用非法 enum 或语义含混
→ 不猜测
→ 请求一次受限 repair

repair 仍失败
→ gate closed
→ Generator 不运行
```

---

# 3. 硬边界

## 3.1 工作区

所有写入仅限：

```text
D:\Novel
```

使用现有 workspace guard。

## 3.2 不得修改生产资料

以下目录测试前后必须字节级不变：

```text
novel-rag/stories/*/canon/
novel-rag/stories/*/history/
novel-rag/stories/*/outline/
novel-rag/stories/*/character-state/
novel-rag/stories/*/world-state/
novel-rag/stories/*/registry/
novel-rag/index/shared.db
novel-rag/index/stories/*.db
```

测试 runtime、test fixture、代码、测试和文档允许变化。

## 3.3 本次允许修改

按真实仓库位置最小修改：

```text
novel_rag/planning.py
novel_rag/codex_executor.py
novel_rag/<真实 generation_plan schema/validator 模块>
novel_rag/<真实 response parser 模块>
novel_rag/<真实 structured error 模块>

scripts/run_codex_self_e2e.py
tests/
novel-rag/shared/judgment/
novel-rag/shared/templates/
novel-rag/ARCHITECTURE.md
novel-rag/WORKFLOW.md
```

只有确有必要时才更新 active Judgment Spec。

若更新持久化 Judgment Spec：

- 必须新增版本。
- 原版进入 deprecated。
- 更新 manifest/version-map/module-defaults。
- 禁止原地无痕覆盖。

## 3.4 本次禁止修改

不得修改：

- Outline resolve 语义。
- Ruler 语义。
- Generator Spec。
- Audit Spec。
- B/C/S/A 判定标准。
- production CLI 的正式故事接入。
- 正式回写。
- Revision/Reviser。
- 前端。
- 模型供应商体系。
- fake 的预制答案。
- E2E 测试的核心期望。

生产 CLI 第 15 项的 active production Outline / executor 接入问题保持独立，不在本任务处理。

---

# 4. 开始前必须阅读

先读取：

```text
D:\Novel\AGENTS.md                                      # 若存在
D:\Novel\novel-rag\ARCHITECTURE.md
D:\Novel\novel-rag\WORKFLOW.md
D:\Novel\skills\workflow.md
D:\Novel\skills\add_rag.md
D:\Novel\skills\update.md
```

读取真实代码并定位：

```text
CodexStageExecutor
Judgment stage prompt builder
Judgment response parser
generation_plan schema
generation_plan validator
outline coverage validator
node disposition enum
node treatment enum
relative weight / budget enum
information release schema
runtime transaction writer
structured error model
E2E stage resume support
```

必须读取当前 active Judgment 模块：

```text
novel-rag/shared/judgment/active/**
novel-rag/shared/registry/module-defaults.yaml
novel-rag/shared/registry/version-map.yaml
```

读取测试：

```text
tests/test_planning_pipeline.py
tests/test_judgment_input_builder.py
tests/test_generation_plan_validation.py
tests/<真实 Codex executor tests>
scripts/run_codex_self_e2e.py
scripts/verify_planning_pipeline.py
```

读取失败原始响应：

```text
tests/runtime/e2e-20260727-real-02/logs/codex/02-judgment-*/last-message.json
```

不得只根据失败报告推断原始结构。

---

# 5. Schema 为唯一真相源

闭合实现前生成内部事实表：

```yaml
judgment_contract_facts:
  schema_location:
  validator_location:
  parser_location:
  prompt_location:

  root_shape:
  outline_coverage_shape:
  required_root_fields:
  required_scene_fields:
  required_node_fields:

  enums:
    importance:
    disposition:
    treatment:
    primary_function:
    information_release:
    scene_type:

  count_fields:
  coverage_identity_fields:
  merge_requirements:
  compression_requirements:
  forbidden_combinations:
```

要求：

- 以当前运行时 validator/schema 为唯一真相源。
- 文档示例只用于核对，不得覆盖真实代码。
- 禁止在 workflow 中猜 treatment enum 后直接硬编码。
- 若 schema 与 active Judgment Spec 不一致，必须明确选择一个 authoritative contract，并同步另一方。
- 同步时需要测试证明没有破坏 fake Foundation。

已知 chapter node 主 disposition 此前规范为：

```text
expanded
preserved
compressed
merged
deferred
deleted
blocked
```

`complete` 不是合法 disposition。

treatment 的合法 enum 必须从当前代码和 active Spec 中读取，不得凭经验假定。

---

# 6. 失败分类

将 Judgment 输出失败拆成三类。

## 6.1 Parse Failure

例如：

- 不是合法 JSON/YAML。
- 多个根对象。
- markdown fence 无法可靠提取。
- 截断。
- 非结构化解释混入。

处理：

```text
JUDGMENT_OUTPUT_PARSE_FAILED
```

允许进入一次 repair，但不能先做字段猜测。

## 6.2 Safe Structural Difference

结构不同，但语义无歧义，例如：

```yaml
outline_coverage:
  - node...
```

而 canonical schema 需要：

```yaml
outline_coverage:
  expected_node_count: 10
  covered_node_count: 10
  nodes:
    - node...
```

这种情况允许 deterministic canonicalization。

## 6.3 Semantic / Enum Invalidity

例如：

```yaml
disposition: complete
treatment: complete
```

这类字段需要模型在合法 enum 中重新选择，adapter 不得猜测。

处理：

```text
JUDGMENT_OUTPUT_REPAIR_REQUIRED
```

---

# 7. Lossless Raw Preservation

真实模型每次响应必须先原样保存：

```text
runtime/<task_id>/judgment/
├── raw-response-attempt-01.json
├── parsed-response-attempt-01.yaml
├── canonicalization-report-attempt-01.yaml
├── validation-report-attempt-01.yaml
```

如触发 repair：

```text
├── repair-request-attempt-02.yaml
├── raw-response-attempt-02.json
├── parsed-response-attempt-02.yaml
├── canonicalization-report-attempt-02.yaml
├── validation-report-attempt-02.yaml
└── generation-plan.yaml
```

要求：

- 不覆盖原始响应。
- 不修改 attempt 01 伪装成模型原生输出。
- final `generation-plan.yaml` 只能来自通过 validator 的 canonical output。
- 不保存隐藏链式推理。
- transport headers、token、凭证必须脱敏。

---

# 8. Safe Canonicalization

实现独立、可测试、幂等的 canonicalizer。

建议接口仅表示职责：

```python
canonicalize_judgment_output(
    parsed: Mapping[str, object],
    *,
    judgment_contract: JudgmentContract,
    expected_outline_node_ids: Sequence[str],
) -> CanonicalizationResult
```

实际命名服从仓库。

输出：

```yaml
canonicalization_result:
  changed:
  safe:
  canonical:
  operations:
    - path:
      operation:
      before_type:
      after_type:
      reason:
  warnings:
    -
  unresolved_errors:
    -
```

## 8.1 允许的转换

只有确定性、无语义歧义的转换允许自动执行。

### A. `outline_coverage` list → mapping

输入：

```yaml
outline_coverage:
  - outline_node_id: n1
  - outline_node_id: n2
```

canonical：

```yaml
outline_coverage:
  expected_node_count: <来自 Judgment input 的唯一节点数量>
  covered_node_count: <通过唯一 node ID 计算>
  nodes:
    - outline_node_id: n1
    - outline_node_id: n2
```

约束：

- `expected_node_count` 只能来自当前 Judgment input / execution contract 的真实 chapter node 集。
- `covered_node_count` 必须根据唯一合法 node ID 计算。
- 不信任模型自报 count。
- 重复 node ID 不计为多条。
- 未知 node ID 产生错误。
- 缺失 node ID 产生错误。
- list 元素顺序必须保持。
- list 元素内容不得被删改。
- canonicalizer 不填补缺失节点语义。

### B. 已有 mapping 的计数归一

若 mapping 已有：

```yaml
expected:
covered:
nodes:
```

或当前真实 parser 明确支持的历史别名，可转换为 canonical 字段。

但别名集合必须：

- 在代码中集中定义。
- 有版本注释。
- 有测试。
- 不使用模糊匹配。
- 不把未知字段当别名。

### C. 根 wrapper

如果真实输出缺少/多一层当前项目明确允许的历史 wrapper，可进行唯一确定的 unwrap/wrap。

禁止通过“找到看起来像 scenes 的对象”进行模糊提取。

### D. 空值归一

只有 schema 明确允许时：

```text
null → []
null → {}
```

否则保留并让 validator 报错。

## 8.2 禁止自动转换

不得自动：

- `complete → preserved`
- `complete → expanded`
- `complete → normal`
- 将未知 treatment 猜成 compress/merge/expand。
- 修改 importance。
- 修改 relative_weight。
- 修改 scene 拆分。
- 修改节点顺序。
- 自动生成 merge target。
- 自动删除未知字段。
- 自动删除重复节点。
- 自动补足缺失节点。
- 自动改 information release。
- 根据节点文字重新做 Judgment。

## 8.3 幂等

必须满足：

```text
canonicalize(canonicalize(x)) == canonicalize(x)
```

第二次执行不得产生新 operation。

---

# 9. Canonicalization 后严格验证

第一次 canonicalization 后必须立即运行现有 generation_plan validator。

validator 错误分类输出：

```yaml
judgment_validation:
  valid:
  errors:
    - code:
      path:
      expected:
      actual:
      category: parse | structure | enum | coverage | semantic | identity
      repairable:
  warnings:
    -
```

要求：

- 继续复用现有 validator。
- 不创建“宽松 validator”取代正式 validator。
- canonicalizer 不能把错误标记为 warning 后放行。
- Generator gate 只认正式 validator 的成功结果。

---

# 10. 一次受限 Repair

只有第一次正式 validation 失败且错误被分类为可修复时，允许调用一次真实 Judgment repair。

最多：

```text
1 次
```

不得循环修复。

## 10.1 Repair 输入

必须包含：

```yaml
repair_input:
  stage: judgment_output_repair
  original_judgment_input:
  original_raw_output:
  canonicalized_output:
  validation_errors:
  authoritative_contract:
    required_shape:
    required_fields:
    allowed_enums:
    invariants:
  repair_constraints:
    -
```

不得只发送一句“格式错了重试”。

## 10.2 Repair 约束

明确告诉模型：

```text
你不是重新做 Judgment。
你只修正当前 generation_plan 的结构与非法 enum。
```

必须保持：

- chapter_core。
- scene 数量与 scene 顺序。
- node 顺序。
- node 7 的 importance 与受控信息释放判断。
- node 8 的唯一 S / expand 判断。
- 原有 merge/compress 关系。
- relative weight。
- target budget。
- emotional curve。
- required end state。
- protected elements。
- forbidden reveals。
- source trace。

除非某字段本身正是 validator 报错字段，否则不得改变。

对于非法 enum：

- 必须从 authoritative allowed enum 中选择。
- 选择应依据原输出已有 `event/function/required_effect/judgment_basis/merge target`。
- 不允许发明新 enum。
- 不允许删除节点解决错误。

## 10.3 Repair 输出

只允许返回：

```yaml
repair_result:
  generation_plan:
  repair_summary:
    changed_paths:
      -
    preserved_invariants:
      -
```

如果项目 canonical root 不允许 `repair_result` wrapper，使用项目真实 envelope，但必须保留旁路 repair summary。

禁止输出长篇解释。

## 10.4 Repair 后处理

```text
raw attempt 02
→ parse
→ safe canonicalization
→ strict validate
```

repair 后仍失败：

```text
JUDGMENT_OUTPUT_REPAIR_FAILED
STOP_BEFORE_GENERATOR
```

不得第三次调用模型。

---

# 11. Prompt Contract Hardening

修复运行时后，同步强化真实 Judgment stage 的输出协议，降低未来 repair 概率。

不得依赖 provider 的 strict JSON schema 功能；当前 executor 已明确采用 provider-neutral 开放对象，再由项目 validator 裁定。

Judgment prompt 必须包含：

1. canonical 根结构。
2. `outline_coverage` 的完整 mapping 示例。
3. `expected_node_count / covered_node_count / nodes`。
4. 当前合法 disposition enum。
5. 当前合法 treatment enum。
6. merged/compressed 的必填字段。
7. “禁止使用 complete/done/finished 等自造 enum”。
8. “只返回一个结构化对象”。
9. 输出前自检清单。

建议在 prompt 中注入由代码生成的 compact contract，而不是维护第二份手写 enum。

例如：

```text
The following values are the only legal values.
Do not invent synonyms.
```

contract 生成器必须读取与 validator 同源的 enum，避免 prompt/schema 再次漂移。

---

# 12. Contract 单一来源

避免三份定义继续分叉：

```text
validator enum
Judgment Spec enum
prompt enum
```

实现单一来源策略：

```text
canonical schema / typed constants
→ validator
→ prompt contract rendering
→ tests
```

若当前架构不能立即重构为完全单源，至少：

- 增加一致性测试。
- active Judgment Spec 中声明 schema version。
- prompt 记录 schema version。
- runtime 保存 `judgment_contract_version`。

一致性测试应验证：

```text
prompt allowed enums == validator allowed enums
spec allowed enums == validator allowed enums
```

---

# 13. 错误模型

增加或复用等价错误：

```text
JUDGMENT_OUTPUT_PARSE_FAILED
JUDGMENT_OUTPUT_CANONICALIZATION_FAILED
JUDGMENT_OUTPUT_UNKNOWN_FIELD
JUDGMENT_OUTPUT_INVALID_ENUM
JUDGMENT_OUTPUT_COVERAGE_DUPLICATE
JUDGMENT_OUTPUT_COVERAGE_UNKNOWN_NODE
JUDGMENT_OUTPUT_COVERAGE_MISSING_NODE
JUDGMENT_OUTPUT_COUNT_MISMATCH
JUDGMENT_OUTPUT_REPAIR_REQUIRED
JUDGMENT_OUTPUT_REPAIR_FAILED
JUDGMENT_OUTPUT_SEMANTIC_DRIFT
JUDGMENT_OUTPUT_VALIDATED
STOP_BEFORE_GENERATOR
```

错误必须包含：

- stage。
- attempt。
- retryable。
- task_id。
- path。
- safe source IDs。
- validation error summary。
- 不含隐藏链式推理。

---

# 14. 语义漂移保护

Repair 前后建立 deterministic invariant diff：

```yaml
judgment_invariant_diff:
  chapter_core_changed:
  scene_count_changed:
  scene_order_changed:
  node_order_changed:
  importance_changed:
  node7_information_release_changed:
  node8_priority_changed:
  merge_mapping_changed:
  compression_mapping_changed:
  relative_weight_changed:
  forbidden_reveals_changed:
  protected_elements_changed:
```

默认所有字段必须为：

```text
false
```

允许变化的只有：

- validator 报错路径。
- canonical wrapper/count 字段。
- 非法 enum 替换为合法 enum。
- repair summary。

如果 repair 改变非报错语义字段：

```text
JUDGMENT_OUTPUT_SEMANTIC_DRIFT
STOP_BEFORE_GENERATOR
```

不得放行。

---

# 15. 测试

复用现有测试框架。

可新增：

```text
tests/test_judgment_output_canonicalization.py
tests/test_judgment_output_repair.py
tests/test_judgment_contract_consistency.py
tests/test_judgment_real_response_regression.py
```

## 15.1 Canonicalization 单元测试

至少覆盖：

1. 合法 canonical mapping：no-op。
2. list → mapping。
3. expected count 取自 input，不信任模型。
4. duplicate node ID。
5. unknown node ID。
6. missing node ID。
7. mapping 历史别名。
8. unknown field 不静默删除。
9. `complete` 不被自动映射。
10. importance 不变。
11. scene 顺序不变。
12. 幂等性。

## 15.2 Repair 单元测试

至少覆盖：

1. 非法 disposition 触发一次 repair。
2. 非法 treatment 触发一次 repair。
3. parse failure 可进入 repair。
4. repair 成功后 validator 通过。
5. repair 仍非法后停止。
6. 不允许第二次以上 repair。
7. repair 改 scene 顺序被 semantic drift 拒绝。
8. repair 改 node 8 S 被拒绝。
9. repair 改 node 7 information release 被拒绝。
10. repair 删除节点被拒绝。
11. repair 改 merge mapping 被拒绝。
12. Generator 未在失败时运行。

## 15.3 Prompt/Schema 一致性

测试：

- disposition enum 一致。
- treatment enum 一致。
- required coverage 字段一致。
- schema version 一致。
- active Judgment Spec 与 validator 不漂移。

## 15.4 捕获真实失败响应回归

从：

```text
20260727-real-02 real Judgment raw response
```

制作脱敏测试 fixture。

要求：

- 保留导致失败的结构。
- 不保留 token、用户路径、transport secret。
- list coverage 可 canonicalize。
- `complete` 仍要求 repair。
- fixture 不能被代码按文件名特殊处理。

## 15.5 现有 Foundation 回归

必须继续通过：

- Outline 10 scenarios。
- Planning 14 scenarios。
- Generator 21 scenarios。
- Audit 23 scenarios。
- full unit。
- retrieval。
- isolation。
- workspace guard。
- runtime not indexed。

---

# 16. Real E2E Resume

代码与测试通过后，使用新 run ID：

```text
20260727-real-03
```

若已被占用，生成新的唯一 ID。

不要修改或覆盖：

```text
20260727-real-02
```

## 16.1 优先 Resume

优先复用旧 run 中已经验证通过的只读输入：

```text
Outline Stack
resolved_outline_contract
Ruler raw output
validated execution_contract
writing_context
Judgment input
```

复制到新 runtime，并记录 provenance：

```yaml
resumed_from:
  run_id: 20260727-real-02
  validated_artifacts:
    -
```

不得直接复用旧的非法 generation plan。

如果当前 E2E harness 不支持 stage resume，允许增加：

```text
--resume-from
--start-stage judgment
```

或真实等价能力。

Resume 必须仍执行：

- identity validation。
- artifact hash validation。
- production manifest before/after。
- runtime isolation。

## 16.2 Real Judgment

真实调用：

```text
gpt-5.6-sol
reasoning: high
timeout: existing value
```

执行：

```text
Judgment attempt 01
→ canonicalize
→ validate
→ 必要时 repair attempt 02
→ canonicalize
→ validate
```

要求：

- final generation_plan validated。
- 十节点 10/10。
- node 7 保持受控信息释放。
- node 8 保持唯一 S 或当前验收所需最高权重。
- merge/compress 存在。
- runtime scenes 合法。
- scene Outline 不持久化。
- Generator gate 只在 success 后开启。

## 16.3 Generator

Judgment 通过后继续真实：

```text
Generator Skeleton
→ validator
→ Generator Rendering
→ validator
```

不得人工修改模型产物。

## 16.4 Audit

Generator 通过后继续真实：

```text
Audit
→ audit-report validator
→ revision-plan validator
→ STOP_BEFORE_REVISION
```

本任务不执行 Reviser。

---

# 17. Real E2E 判定

## PASS

满足：

- Judgment 最终 validated。
- Generator Skeleton 运行并通过。
- Rendering 运行并通过。
- Audit 运行并产生合法 report/plan。
- STOP_BEFORE_REVISION。
- production manifest 无变化。

## PASS_WITH_REPAIR

允许的成功状态：

- Judgment attempt 01 不合法。
- safe canonicalization 不足。
- 唯一 repair 成功。
- invariant diff 无语义漂移。
- 后续 Generator/Audit 完成。

必须记录 repair 发生，不能伪装 attempt 01 原生通过。

## REAL_JUDGMENT_FAIL

- parse/canonicalization/repair 后仍不合法。
- repair 语义漂移。
- coverage 不完整。
- 不允许进入 Generator。

## REAL_GENERATOR_FAIL / REAL_AUDIT_FAIL

Judgment 已闭合，但后续真实阶段失败。保留证据，按阶段报告，不在本任务扩大修复范围；只有与 Judgment contract adapter 直接相关的错误才允许修。

---

# 18. 实现修复轮次

本 workflow 允许：

```text
最多 2 轮代码修复
```

一轮定义为：

```text
修改代码
→ 相关测试
→ 全量 Foundation 回归
→ 新 runtime 真实 Judgment/E2E
```

不计算 deterministic unit test 的普通红绿循环。

超过两轮仍失败：

- 停止。
- 保留所有 attempt。
- 报告根因。
- 不放宽 validator。
- 不无限烧额度。

---

# 19. 生产 CLI 问题保持独立

当前旧 verifier 第 15 项仍可能报告：

```text
missing_series_volume_chapter_outline
no_real_stage_executor
```

原因是：

- production story 尚未正式导入 active series/volume/chapter Outline。
- real executor 当前通过隔离 service 注入，未接 production CLI。

本任务完成 Judgment 闭合后，不得顺手改 production CLI 让该项变绿。

最终报告单独写：

```text
Production CLI real planning: out of scope / still blocked
```

---

# 20. 文档

更新：

```text
novel-rag/ARCHITECTURE.md
novel-rag/WORKFLOW.md
```

记录：

- Judgment raw preservation。
- safe canonicalization。
- strict validation。
- one-shot repair。
- invariant diff。
- schema/prompt 单一来源。
- stage resume。
- PASS_WITH_REPAIR。
- repair 失败仍 STOP_BEFORE_GENERATOR。

如更新 Judgment Spec，记录新版本及 supersedes。

---

# 21. 完成定义

全部满足才称为 Judgment Contract Closure 完成：

- [ ] 读取真实 schema/validator/prompt/spec。
- [ ] 输出 contract facts。
- [ ] raw response lossless 保存。
- [ ] safe canonicalizer。
- [ ] list coverage → canonical mapping。
- [ ] count 从真实 input 计算。
- [ ] duplicate/unknown/missing node 拒绝。
- [ ] unknown field 不静默删除。
- [ ] `complete` 不被 adapter 猜测映射。
- [ ] 正式 validator 继续作为唯一 gate。
- [ ] 一次受限 repair。
- [ ] repair allowed enum 来自 authoritative schema。
- [ ] semantic invariant diff。
- [ ] repair 最多一次。
- [ ] prompt/schema/spec 一致性测试。
- [ ] 真实失败响应回归 fixture。
- [ ] Foundation 全部回归通过。
- [ ] 新 run ID。
- [ ] 真实 Judgment validated。
- [ ] Generator Skeleton 真实运行。
- [ ] Rendering 真实运行。
- [ ] Audit 真实运行。
- [ ] STOP_BEFORE_REVISION。
- [ ] runtime 不索引。
- [ ] production manifest NO CHANGES。
- [ ] production CLI 问题未混入本任务。
- [ ] 最终报告区分原生通过和 repair 通过。

---

# 22. 最终报告格式

```markdown
# Judgment Output Contract Closure

## 总体结果
- status: PASS | PASS_WITH_REPAIR | REAL_JUDGMENT_FAIL | REAL_GENERATOR_FAIL | REAL_AUDIT_FAIL
- run_id:
- resumed_from:
- executor:

## Contract Facts
- schema:
- validator:
- prompt:
- active Judgment Spec:
- contract version:
- disposition enum:
- treatment enum:

## 实现
- raw preservation:
- canonicalizer:
- one-shot repair:
- invariant diff:
- prompt hardening:
- stage resume:

## 原失败回归
- source fixture:
- list coverage canonicalization:
- illegal complete handling:
- result:

## Real Judgment
- attempt count:
- attempt 01:
- repair:
- final validation:
- node coverage:
- node 7:
- node 8:
- merge/compress:
- semantic drift:

## Real Generator
- skeleton:
- rendering:
- validations:

## Real Audit
- result:
- highest severity:
- release_allowed:
- revision plan:
- STOP_BEFORE_REVISION:

## 测试
- unit:
- Foundation verifiers:
- retrieval:
- isolation:
- workspace:
- runtime not indexed:

## 正式资料保护
- before:
- after:
- diff:

## Production CLI
- status:
- reason:

## 修改文件
- path：作用

## 未解决问题
- 无 / 明确列出
```

不得将：

```text
adapter 静默把 complete 映射成某个合法值
```

报告为成功。

不得将：

```text
repair 改变原 Judgment 语义后通过
```

报告为闭合成功。
