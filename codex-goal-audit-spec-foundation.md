---
name: codex-goal-audit-spec-foundation
description: 在 D:\Novel 现有小说 RAG 工程中正式落地多层 Audit Spec、审计输入输出合同、严重级别、回退策略、revision plan 与可测试验证；不执行自动正式回写。
mode: goal
workspace: D:\Novel
---

# Goal：Audit Spec 正式落地

在当前 `D:\Novel` 工程中正式建立：

```text
novel-rag/shared/audit/
```

使系统能够对：

```text
execution_contract
generation_plan
writing_context
skeleton-draft.md
rendered-draft.md
draft coverage
Canon / History / State
active Style Audit
```

执行分层审计，并输出：

```text
audit-report.yaml
revision-plan.yaml
```

审计顺序必须为：

```text
Ruler 合规
→ 大纲与 Canon
→ 连续性
→ 人物
→ Judgment 执行
→ 场景结构与节奏
→ 文风
→ 句词
```

不得发现事实或结构错误后先润色句词。

本任务只落地 Audit Spec、输入输出合同、选择机制、审计 runner 边界、validator、报告与 revision plan。不得自动正式回写正文或 State。

---

# 1. 工作区与范围边界

## 1.1 工作区

所有读写仅限：

```text
D:\Novel
```

写入前必须进行绝对路径规范化与 workspace guard。

## 1.2 允许修改

```text
D:\Novel\novel_rag\
D:\Novel\novel-rag\shared\audit\
D:\Novel\novel-rag\shared\templates\
D:\Novel\novel-rag\shared\registry\
D:\Novel\novel-rag\ARCHITECTURE.md
D:\Novel\novel-rag\WORKFLOW.md
D:\Novel\tests\
D:\Novel\scripts\
```

按真实模块映射，允许最小修改 module map/version map。

## 1.3 禁止修改

不得修改生产资料：

```text
stories/<story_id>/canon/
stories/<story_id>/history/
stories/<story_id>/outline/
stories/<story_id>/character-state/
stories/<story_id>/world-state/
```

不得实现：

- 自动正式修订并覆盖 rendered draft。
- 用户确认流程。
- History 回写。
- Character State 回写。
- World State 回写。
- Outline 完成标记。
- 自动晋升 feedback。
- Generator 重新设计。
- Planning Pipeline 重新设计。
- 新 provider。
- 前端。
- 流式 Audit。

第一版坚持：

```text
非流式
单事务
完整审计后返回
```

## 1.4 持久化与 Runtime

进入正式 RAG：

- Audit Specs。
- 审计维度。
- 检查模板。
- 严重级别。
- 自动修复边界。
- 回退阶段规则。
- 失败阈值。
- 修订排序规则。
- task/scene 专项审计规范。

不进入正式 RAG：

- `audit_input`。
- `audit-report.yaml`。
- `revision-plan.yaml`。
- 本次问题定位。
- 本次差异。
- 本次修订结果。
- 未确认正文。

---

# 2. 前置门禁

先验证：

## 2.1 Planning Pipeline

- execution_contract 有效。
- generation_plan 有效。
- writing_context 可用。
- provenance 可追踪。
- Ruler/Judgment 输出 validator 已存在。

## 2.2 Generator Foundation

至少存在真实等价能力：

```text
Generator Specs
generator_input
skeleton-draft.md
rendered-draft.md
draft coverage
skeleton validation
rendering validation
STOP_BEFORE_AUDIT
```

如果 Generator Foundation 不存在或测试失败：

```text
STOP
Blocked by Generator Foundation
```

不得在本任务中一边补 Generator 核心逻辑，一边实现 Audit。

允许的兼容工作仅限：

- 读取现有 draft envelope。
- 增加 Audit 所需只读 adapter。
- 对旧 fixture 提供测试级转换。

---

# 3. 开始前必须阅读

```text
D:\Novel\AGENTS.md                           # 若存在
D:\Novel\novel-rag\ARCHITECTURE.md
D:\Novel\novel-rag\WORKFLOW.md
D:\Novel\skills\workflow.md
D:\Novel\skills\add_rag.md
D:\Novel\skills\update.md

D:\Novel\novel_rag\cli.py
D:\Novel\novel_rag\config.py
D:\Novel\novel_rag\documents.py
D:\Novel\novel_rag\index.py
D:\Novel\novel_rag\layout.py
D:\Novel\novel_rag\scaffold.py
D:\Novel\novel_rag\service.py
D:\Novel\novel_rag\chunking.py

D:\Novel\novel-rag\shared\style-audit\
D:\Novel\novel-rag\shared\generator\
D:\Novel\novel-rag\shared\judgment\
D:\Novel\novel-rag\shared\rules\
D:\Novel\novel-rag\shared\registry\
D:\Novel\novel-rag\shared\templates\
```

定位并阅读：

- generator runtime。
- draft coverage。
- module selector。
- executor protocol。
- structured error。
- current audit scripts。
- existing chapter audit fixtures。
- retrieval runner。
- multi-story isolation runner。

不要假设现有 `scripts/audit_*.py` 可直接成为通用 Audit。先判断它们是一次性脚本、可复用库、旧实验还是正式入口。

不得把章节特定硬编码迁入通用 Audit。

---

# 4. 基线与生产资料保护

修改前：

- 运行全量测试。
- 运行现有 retrieval。
- 运行 isolation。
- 记录 audit scripts 当前行为。
- 生成 production manifest。

manifest 覆盖：

```text
stories/*/canon
stories/*/history
stories/*/outline
stories/*/character-state
stories/*/world-state
```

任务完成后必须一致。

---

# 5. Audit 职责

Audit 必须同时回答：

```text
写对了没有？
有没有按计划写？
```

必须检查：

1. Ruler 合规。
2. 大纲与 Canon。
3. 连续性。
4. 人物。
5. Judgment 执行。
6. 场景结构与节奏。
7. 文风。
8. 句词。

Audit 不得：

- 重新生成正文。
- 重新裁决资料版本。
- 静默修改 execution_contract。
- 静默修改 generation_plan。
- 用文风标准改变剧情结果。
- 因局部句词问题重跑整章 Judgment。
- 直接覆盖 rendered draft。
- 自动写 History/State。
- 把审计推断写成 Canon。
- 输出隐藏链式推理。

---

# 6. 目录结构

落地等价结构：

```text
novel-rag/shared/audit/
├── active/
│   ├── global/
│   │   ├── audit-master-v1.0.yaml
│   │   ├── audit-ruler-compliance-v1.0.yaml
│   │   ├── audit-outline-canon-v1.0.yaml
│   │   ├── audit-continuity-v1.0.yaml
│   │   ├── audit-character-v1.0.yaml
│   │   ├── audit-judgment-execution-v1.0.yaml
│   │   ├── audit-structure-v1.0.yaml
│   │   ├── audit-style-v1.0.yaml
│   │   └── audit-wording-v1.0.yaml
│   ├── task-specific/
│   └── scene-specific/
├── deprecated/
├── manifest.yaml
└── README.md
```

模板：

```text
novel-rag/shared/templates/audit-spec.yaml
novel-rag/shared/templates/audit-report.yaml
novel-rag/shared/templates/revision-plan.yaml
```

按真实命名规范调整，但必须保留模块化与版本化。

---

# 7. Audit Spec 元数据与 Schema

```yaml
metadata:
  story_id: shared
  timeline_id: shared
  document_type: audit_spec
  module_type: audit

  audit_id:
  title:
  audit_scope: global | story | timeline | task | scene | dimension
  dimension:
  task_type:
  scene_type:

  priority:
  enforcement: mandatory | preferred | advisory

  version:
  status: active | draft | deprecated | archived
  supersedes:

  created_at:
  updated_at:

audit:
  purpose:

  required_inputs:
    -

  applicable_when:
    task_types:
      -
    scene_types:
      -
    dimensions:
      -

  dimensions:
    -

  checks:
    -

  evidence_policy:
  severity_policy:
  threshold_policy:
  auto_fix_policy:
  fallback_policy:
  rerun_conditions:

  prohibited_fixes:
    -

  report_contract:
  revision_contract:

  completion_criteria:
    -
```

validator 至少检查：

- dimension 合法。
- severity 合法。
- required_inputs 合法。
- auto_fix 与 severity 不矛盾。
- fallback stage 合法。
- Audit 不得允许修改 Ruler hard contract。
- Style Audit 不得先于事实层。
- cosmetic issue 不得触发 Ruler/Judgment 重跑。
- critical issue 不得被标记为 cosmetic auto-fix。
- report/revision contract 可机器解析。
- 一次性 report 不得伪装成 Audit Spec。

---

# 8. Audit 模块选择

复用 module map / active version。

选择能力等价于：

```text
audit master mandatory
+ 各基础 dimension mandatory
+ story override
+ timeline override
+ task-specific
+ scene-specific
+ active Style Audit
+ exceptions
```

输出：

```yaml
audit_module_selection:
  selected:
    - audit_id:
      version:
      dimension:
      source_path:
      enforcement:
      reason:
  excluded:
    -
  conflicts:
    -
```

要求：

- 不串 story/timeline。
- deprecated 排除。
- Style Audit 只作为文风与句词层输入。
- 章节专项模块不能覆盖事实层 mandatory check。
- 冲突停止，不静默选取。

---

# 9. Audit Input Contract

唯一输入：

```yaml
audit_input:
  metadata:
    task_id:
    audit_run_id:
    status: runtime
    story_id:
    timeline_id:
    volume:
    chapter:
    scene:
    task_type:
    scene_types:

  execution_contract:
  generation_plan:
  writing_context:

  generator_input:
  skeleton_draft:
  rendered_draft:
  draft_coverage:
  generator_validations:

  resolved_outline_contract:
  canon_constraints:
  relevant_history:
  current_character_state:
  current_world_state:

  active_audit_specs:
    -
  active_style_rules:
    -

  provenance:
    -
```

要求：

- identity 全部一致。
- execution_contract/generation_plan 已验证。
- rendered draft 基于已验证 skeleton。
- 缺 draft coverage：输入失败或至少 major，按 master policy。
- relevant History 最小化。
- State 只读。
- Canon 只取相关部分。
- 不注入整部作品。
- 不使用其他 timeline。
- Draft/runtime 不进入索引。
- Audit 不从原始 Outline 自行 resolve。

---

# 10. Audit Report Contract

输出：

```yaml
audit_report:
  metadata:
    task_id:
    audit_run_id:
    status: runtime
    result: pass | pass_with_warnings | fail
    highest_severity:
    created_at:

  summary:
    issue_count:
    blocking_count:
    rerun_required:
    recommended_fallback_stage:

  dimension_results:
    - dimension:
      status:
      checks_total:
      checks_passed:
      issues:
        -

  issues:
    - issue_id:
      dimension:
      severity:
      code:
      title:
      description:
      evidence:
        draft_spans:
          -
        source_ids:
          -
        plan_node_ids:
          -
        contract_items:
          -
      expected:
      actual:
      affected_scope:
      fix_scope:
      auto_fix_allowed:
      fallback_stage:
      blocks_release:
      dependencies:
        -
      source_trace:
        -

  completion:
    mandatory_checks_complete:
    unresolved_critical:
    unresolved_major:
    release_allowed:
```

要求：

- 每个问题有唯一 issue_id。
- 每个问题有证据。
- 每个问题定位 dimension。
- 可定位 draft span、contract、plan、source。
- 同一根因避免重复报告，可 linked。
- 不记录隐藏链式推理。
- `pass` 不允许存在 blocking issue。

---

# 11. Revision Plan Contract

```yaml
revision_plan:
  metadata:
    task_id:
    audit_run_id:
    status: runtime
    based_on_report:
    created_at:

  strategy:
    maximum_rounds:
    current_round:
    fallback_stage:
    rerun_ruler:
    rerun_judgment:
    rerun_skeleton:
    rerun_rendering:

  ordered_actions:
    - action_id:
      order:
      issue_ids:
        -
      category:
      target:
      operation:
      constraints:
        -
      preserve:
        -
      prohibited_changes:
        -
      validation_after:
        -
      auto_executable:
      requires_user_confirmation:
      dependencies:
        -

  completion_checks:
    -
```

Revision Plan 只描述怎么修，不执行正式回写。

要求：

- 按严重级别与修订层级排序。
- 先事实结构，后文风句词。
- 后续 action 不破坏前序修复。
- 明确 preserve/prohibited changes。
- 明确重跑阶段。
- cosmetic 不触发整章重做。
- critical fact conflict 不得局部润色。

---

# 12. 严重级别

固定支持：

```text
critical
major
moderate
minor
cosmetic
```

## critical

- 改变大纲核心结果。
- 混入其他世界线。
- 使用废弃设定。
- 角色知道不应知道的信息。
- 提前揭露核心秘密。
- 核心节点遗漏。
- 违反 must_not_happen。
- execution_contract 身份不一致。
- production state 未授权写入。

处理：

- fail。
- blocks_release。
- 禁止 cosmetic auto-fix。
- 回退对应上游。

## major

- 关键人物严重失真。
- Judgment 主次严重失衡。
- B 级过渡抢占核心篇幅。
- C 级回流。
- 战斗无法成立。
- 关系变化缺过程。
- 核心节点篇幅严重不足。
- merged node 被错误拆开。

## moderate

- 情绪曲线失衡。
- 场景转折不清。
- 信息释放过快/过慢。
- 多段重复同一功能。
- 局部结构失衡。

## minor

- 个别句式机械。
- 局部动作重复。
- 连接词单调。
- 单句含混。
- 少量语气漂移但不改变人物判断。

## cosmetic

- 标点。
- 个别词汇。
- 轻微节奏。
- 不影响事实人物结构的表面问题。

---

# 13. 八层审计

## 13.1 Ruler 合规

输出等价字段：

```yaml
ruler_audit:
  must_happen_complete:
  must_preserve_intact:
  prohibited_events_absent:
  forbidden_reveals_absent:
  canon_limits_respected:
  character_limits_respected:
  allowed_inventions_not_exceeded:
  exceptions_used_legally:
```

检查：

- must_happen。
- must_preserve。
- must_not_happen。
- forbidden_reveals。
- allowed inventions。
- exceptions。
- 大纲结果。
- story/timeline。
- 其他世界线混入。

## 13.2 大纲与 Canon

比较：

```text
resolved_outline_contract
execution_contract
rendered draft
relevant Canon
```

检查事件结果、胜负、生死、关系变化、能力边界、世界规则、道具、地点和因果。

未来 Outline 不得被当成当前事实，Agent 推断不得写成 Canon。

## 13.3 连续性

检查：

- 时间。
- 地点。
- 人物位置。
- 伤势。
- 道具。
- 能力消耗。
- 已知与未知信息。
- 关系状态。
- 上一场景未完成动作。
- 已发生事件是否再次写成首次。
- 场景入口与 immediate previous scene。
- 当前 State 是否被未来 Outline 污染。

## 13.4 人物

人物行动必须符合：

```text
性格核心
+ 当前状态
+ 已知信息
+ 当前目标
+ 人物关系
+ 当前压力
+ 实际能力
```

检查降智、失忆、知识越界、核心性格突变、隐藏内心直说、说明工具化、关系变化无过程、语气同质。

## 13.5 Judgment 执行

```yaml
judgment_audit:
  chapter_core_visible:
  core_nodes_received_priority:
  node_order_respected:
  merged_nodes_remain_merged:
  b_nodes_within_budget:
  c_nodes_absent:
  emotional_curve_respected:
  information_release_respected:
  unauthorized_expansion:
  unauthorized_symbolism:
  transition_overwriting:
  density_distribution:
```

检查：

- S 是否突出。
- 授权 A 是否落实。
- 未授权 A 是否强化。
- B 是否超预算。
- C 是否回流。
- merge/compress 是否保持。
- 核心是否比过渡完整。
- 情绪与信息释放。
- 平均润色。
- 未授权心理、环境、回忆、意象。

## 13.6 场景结构与节奏

检查：

- 开场基准。
- 场景目标。
- 冲突升级。
- 行动—反馈—判断链。
- 节点衔接。
- 转折。
- 高潮。
- 结果与后果。
- 退出条件。
- 章节收束。
- 过渡过长。
- 核心场景被摘要。
- 后半章被压缩。
- 重复叙事功能。

## 13.7 文风

使用 active Style Audit：

```yaml
style_audit:
  viewpoint_consistency:
  narrative_distance:
  sentence_rhythm:
  paragraph_density:
  action_clarity:
  dialogue_authenticity:
  emotional_tension:
  sensory_specificity:
  information_density:
  repetition:
  connector_usage:
  sound_expression:
  metaphor_control:
  scene_transition:
  ending_strength:
  forbidden_patterns:
```

识别：

- 大纲腔。
- 摘要腔。
- AI 式总结。
- 空泛情绪。
- 重复表达。
- 人物语气同质。
- 过度解释。
- 比喻堆积。
- 句式节奏单一。
- 转场机械。
- 对话只说明。
- 否定前置滥用。
- 相同动作连续使用。
- 空泛缓冲词过多。
- 声音/连接/感官词机械配给。
- 华丽语言掩盖事件不足。

文风不得改变大纲、Canon、人物认知或 Judgment 主次。

## 13.8 句词

只在前七层完成后执行。

检查标点、错别字、病句、指代、歧义、局部重复、连接词、缓冲词、句长和对话标点。

句词层不得重写结构、动机、事实或核心节点。

---

# 14. 修订顺序与回退

固定顺序：

```text
1. Ruler 合规错误
2. 大纲与 Canon 错误
3. 连续性错误
4. 人物错误
5. Judgment 执行错误
6. 场景结构与节奏
7. 文风
8. 句词
```

默认最多规划三轮：

1. 事实与结构。
2. 场景与文风。
3. 句词与最终验证。

只在以下情况要求重跑 Judgment：

- 章节中心判断错误。
- 场景划分错误。
- 多数节点权重失真。
- Outline 结构变化。
- Ruler contract 变化。

局部句词、标点、单段节奏不得重跑 Judgment。

合法 fallback stage：

```text
ruler
judgment
generator_skeleton
generator_rendering
local_revision
none
```

---

# 15. 自动修复边界

本任务不执行正式自动修订，只定义权限。

默认：

```text
critical → 不自动修，回退上游
major → 默认不自动，只生成 revision action
moderate → 可生成定向修订计划
minor → 可标局部自动
cosmetic → 可标局部自动
```

即使 `auto_fix_allowed=true`：

- 本任务也只输出 plan。
- 不覆盖 rendered draft。
- 不改 production files。
- 不修改 contract/plan。
- 不绕过后续 Reviser validator。

---

# 16. Release Gate

Audit master 定义：

```yaml
release_gate:
  critical_allowed: 0
  major_allowed: 0
  moderate_allowed:
  minor_allowed:
  cosmetic_allowed:
  mandatory_dimensions_required:
    -
```

要求：

- critical > 0：fail。
- major > 0：默认 fail。
- mandatory dimension 未执行：fail。
- generator validation 未通过：Audit input failure。
- `release_allowed=true` 只能在 mandatory checks 完整后出现。
- 其他阈值集中配置。

---

# 17. Runtime

复用当前 task runtime：

```text
runtime/<task_id>/
├── ...
├── audit-input.yaml
├── audit-module-selection.yaml
├── audit-report.yaml
├── revision-plan.yaml
└── audit-stage.yaml
```

要求：

- status runtime。
- 不索引。
- 原子写。
- Audit 失败不得标记 success。
- 可保留 failure report。
- 不覆盖 rendered draft。
- 不写 History/State/Outline。
- 不输出隐藏链式推理。
- repeated run 有唯一 audit_run_id。

---

# 18. Executor 边界

优先复用现有 stage executor，可扩展：

```text
audit
```

或按真实架构拆分 factual/narrative/style，最终汇总为一个 report 和一个 revision plan。

要求：

- provider-neutral。
- deterministic fake 可注入。
- 生产模式不默认 fake。
- fake 读取输入并返回合法 schema。
- fake 不按文件名硬编码。
- 不把 Python 关键字扫描冒充完整语义 Audit。
- 静态与语义检查结果可区分。

真实模型不可用时报告：

```text
Audit Spec 与结构化审计接线完成
静态与 fake 验收通过
真实语义 Audit 阻塞
```

---

# 19. CLI 与 Service

现有 CLI 中提供等价能力：

```text
audit-spec validate
audit-spec select
audit inspect
audit validate-input
audit run
audit validate-report
audit build-revision-plan
```

`audit run` 顺序：

```text
validate input
→ select specs
→ execute audit
→ validate report
→ build revision plan
→ validate revision plan
→ write runtime
→ STOP_BEFORE_REVISION
```

Service 层至少提供：

```text
select_audit_specs(...)
build_audit_input(...)
validate_audit_input(...)
run_audit(...)
validate_audit_report(...)
build_revision_plan(...)
validate_revision_plan(...)
evaluate_release_gate(...)
```

CLI 只负责参数与展示。

---

# 20. 错误模型

增加等价错误：

```text
AUDIT_SPEC_NOT_FOUND
AUDIT_SPEC_CONFLICT
AUDIT_INPUT_INVALID
AUDIT_IDENTITY_MISMATCH
AUDIT_DRAFT_NOT_VALIDATED
AUDIT_COVERAGE_MISSING
AUDIT_EXECUTION_FAILED
AUDIT_REPORT_INVALID
AUDIT_EVIDENCE_MISSING
AUDIT_MANDATORY_DIMENSION_MISSING
AUDIT_REVISION_PLAN_INVALID
AUDIT_RELEASE_BLOCKED
AUDIT_CROSS_STORY_SOURCE
AUDIT_FORBIDDEN_PERSISTENT_WRITE
AUDIT_PREMATURE_STYLE_FIX
AUDIT_INVALID_FALLBACK_STAGE
WORKSPACE_VIOLATION
STOP_BEFORE_REVISION
```

错误必须结构化，包含 stage/retryable/task ID。

---

# 21. 必须落地的 active Specs

至少建立：

- `audit-master`
- `audit-ruler-compliance`
- `audit-outline-canon`
- `audit-continuity`
- `audit-character`
- `audit-judgment-execution`
- `audit-structure`
- `audit-style`
- `audit-wording`

每个模块：

- versioned。
- active。
- 可独立检索。
- 有 required inputs。
- 有 severity mapping。
- 有 evidence policy。
- 有 completion criteria。

---

# 22. 索引与 Retrieval

Audit Specs 进入：

```text
index/shared.db
```

story override 进入对应隔离范围。

要求：

- `document_type=audit_spec` 精确过滤。
- dimension 精确过滤。
- active only。
- task/scene scope。
- deprecated 排除。
- audit reports/revision plans 不进入索引。
- 其他 story override 不串入。

复用现有 retrieval runner。

---

# 23. 测试夹具

建立不会进入 production 的 fixture：

## fixture-good

核心节点完整、B 压缩、C 不出现、人物知识正确。

## fixture-ruler-violation

遗漏 must_happen，出现 forbidden reveal。

期望：

```text
critical
release blocked
```

## fixture-judgment-violation

B 过长、C 回流、S 被摘要、全篇平均用力。

## fixture-continuity

伤势消失、地点跳变、知识越界、事件重复首次。

## fixture-character

降智、性格突变、关系确认无过程、说明工具化。

## fixture-style-only

只含比喻堆积、连接词机械、对话同质、否定前置滥用。

期望：

- 不重跑 Ruler/Judgment。
- 排在事实层之后。
- 不改变剧情。

## fixture-wording-only

只含标点和少量病句。

期望：

- local_revision。
- 不重跑 Generator 全阶段。

---

# 24. 自动化测试

可新增：

```text
tests/test_audit_spec_schema.py
tests/test_audit_spec_selection.py
tests/test_audit_input.py
tests/test_audit_report_validation.py
tests/test_revision_plan.py
tests/test_audit_release_gate.py
tests/test_audit_runtime.py
```

必须覆盖：

## Spec

- schema。
- active/deprecated。
- version。
- mandatory conflict。
- dimension。
- story override isolation。

## Input

- identity mismatch。
- invalid draft。
- missing coverage。
- cross timeline source。
- production write target 拒绝。

## Report

- severity。
- issue_id。
- evidence。
- draft span。
- source trace。
- mandatory dimension。
- pass/fail consistency。
- duplicate root cause linking。

## Revision Plan

- 修订顺序。
- dependencies。
- preserve。
- prohibited changes。
- fallback stage。
- cosmetic 不重跑 Judgment。
- critical 不自动润色。

## Runtime

- 原子写。
- report 失败不生成 success plan。
- runtime 不索引。
- production manifest 不变。
- STOP_BEFORE_REVISION。

---

# 25. 静态与语义检查区分

允许确定性静态检查：

- node coverage。
- C node presence。
- B budget ratio。
- story/timeline metadata。
- missing must_happen ID。
- deprecated source。
- output envelope。
- 词句统计。

每项标注：

```yaml
check_mode: static | semantic | hybrid
```

静态规则未发现问题不等于语义完全正确。

真实语义 Audit 需要真实 Agent/Model executor。

---

# 26. 文档更新

更新 ARCHITECTURE/WORKFLOW，记录：

- Audit 目录与 modules。
- input/report/revision contract。
- severity/evidence/release gate。
- 修订顺序与 fallback。
- static/semantic 区分。
- runtime。
- CLI。
- STOP_BEFORE_REVISION。
- 不正式回写。

Skills 只最小同步。

---

# 27. 实施顺序

1. Planning/Generator 前置门禁。
2. 基线和 production manifest。
3. Schema、目录、模板。
4. master + 8 dimension Specs。
5. selection/retrieval。
6. audit_input builder/validator。
7. report/severity/evidence/release gate。
8. revision plan/fallback。
9. runtime/CLI。
10. fixtures/static/fake/isolation tests。
11. production manifest compare。
12. real audit（若 executor 可用）。
13. 文档。

---

# 28. 最终验收场景

1. Audit Specs 可独立检索。
2. Deprecated 排除。
3. Story override 不串库。
4. invalid Generator output 拒绝。
5. Ruler violation 标 critical。
6. forbidden reveal 标 critical。
7. B 过长标 major。
8. C 回流能发现。
9. S 被摘要能发现。
10. 知识越界能发现。
11. 其他世界线混入能发现。
12. 连续性错误可定位来源。
13. 人物失真可定位 draft span。
14. 风格不抢在事实层前。
15. 句词不重跑 Judgment。
16. revision 顺序正确。
17. critical 阻止 release。
18. mandatory dimension 缺失阻止 release。
19. report/revision 不索引。
20. 不覆盖 rendered draft。
21. 不写 History/State/Outline。
22. STOP_BEFORE_REVISION。
23. static/fake/real 分开报告。

---

# 29. 完成定义

- [ ] shared audit 目录。
- [ ] Audit Spec schema。
- [ ] audit-report schema。
- [ ] revision-plan schema。
- [ ] master + 8 dimension Specs。
- [ ] active/deprecated/version。
- [ ] module selector。
- [ ] audit_input builder/validator。
- [ ] severity/evidence/release gate。
- [ ] 八层审计。
- [ ] revision order/fallback。
- [ ] static/semantic distinction。
- [ ] runtime。
- [ ] CLI。
- [ ] retrieval/isolation tests。
- [ ] production manifest unchanged。
- [ ] STOP_BEFORE_REVISION。
- [ ] 文档。
- [ ] real status honest。

---

# 30. 最终回复格式

```markdown
## 完成状态
- Audit Spec Foundation：
- Static validation：
- Fake integration：
- Real semantic audit：

## 修改文件
- path：作用

## Active Audit Specs
- audit_id / version / dimension / scope

## 实际 CLI
```text
真实命令
```

## 测试结果
- 命令：
- 结果：

## Report/Revision 验收
- highest severity：
- release gate：
- revision order：
- STOP_BEFORE_REVISION：

## 正式资料保护
- manifest before：
- manifest after：
- result：

## 未解决问题
- 无 / 明确列出
```

不得把静态检查与 fake integration 描述成真实语义审计全部完成。
