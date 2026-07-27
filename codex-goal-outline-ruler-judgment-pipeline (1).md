---
name: codex-goal-outline-ruler-judgment-pipeline
description: 在 D:\Novel 现有小说 RAG 工程中，将分层 Outline 的 resolved_outline_contract 接入 Ruler 与 Judgment，生成 execution_contract 和 generation_plan，并在 Generator 之前停止。
mode: goal
workspace: D:\Novel
recommended_reasoning: high
depends_on:
  - codex-goal-hierarchical-outline-mvp
---

# Goal：Outline 接入 Ruler / Judgment Planning Pipeline

工作区：

```text
D:\Novel
```

直接检查、修改并测试现有仓库。不要只输出架构建议，不要在聊天中模拟实现，不要另建一套与现有工程平行的 Pipeline。

本次只打通：

```text
写作坐标
→ 精确检索 Outline Stack
→ resolve 为 resolved_outline_contract
→ 构造 Ruler 输入
→ 运行 Ruler
→ 校验 execution_contract
→ 构造 Judgment 输入与 writing_context
→ 运行 Judgment
→ 校验 generation_plan
→ 停止
```

本次明确不进入：

```text
Generator
正文生成
Audit
Reviser
State Delta
正式回写
```

---

# 1. 不可违反的硬约束

## 1.1 写入边界

所有读取、临时文件和持久化写入必须位于：

```text
D:\Novel
```

写入前必须对规范化绝对路径执行工作区边界校验。

禁止：

- 写入 `D:\Novel` 之外。
- 使用用户目录、系统临时目录或其他磁盘保存产物。
- 创建另一套仓库。
- 调用未经现有工程配置的外部 API。
- 为了测试修改系统级环境。
- 绕过现有 workspace guard。

若真实模型执行依赖的工具会在 `D:\Novel` 外创建会话文件，而现有安全层不允许该行为：

1. 不得关闭 workspace guard。
2. 不得伪造“真实模型验收通过”。
3. 单元测试与集成测试继续使用合法的测试执行后端。
4. 最终报告明确标记 real-run 被 workspace violation 或 transport 限制阻塞。

## 1.2 数据保护

本次运行前后，下列正式资料必须保持字节级不变：

```text
novel-rag/stories/<story_id>/history/
novel-rag/stories/<story_id>/character-state/
novel-rag/stories/<story_id>/world-state/
novel-rag/stories/<story_id>/canon/
novel-rag/stories/<story_id>/outline/
```

例外：

- 本任务若需要新增纯测试 fixture，只能写入测试目录。
- 不得在本任务中顺手导入、改写或重新版本化生产 Outline。
- planning run 只能写 runtime 或 stdout。

不得根据以下任何内容更新 current state：

```text
resolved_outline_contract
execution_contract
writing_context
generation_plan
Ruler 输出
Judgment 输出
测试夹具
```

## 1.3 范围限制

本次不得实现或修改：

- Generator 执行。
- 骨架稿生成。
- 文风渲染。
- 正文生成。
- Audit。
- 自动修订。
- History 回写。
- Character State 回写。
- World State 回写。
- Outline 完成标记。
- 伏笔台账。
- approved-samples。
- feedback。
- 前端。
- 新的数据库体系。
- 新的模型供应商体系。
- 与本任务无关的 RAG 重构。

## 1.4 复用现有工程

必须优先复用真实仓库中的：

```text
D:\Novel\novel_rag\
D:\Novel\novel-rag\
D:\Novel\scripts\
D:\Novel\tests\
```

不得未读代码便假设：

- Outline MVP 最终采用了哪些命令名。
- `resolved_outline_contract` 的真实 schema。
- 当前 CLI 框架。
- 当前索引后端。
- 当前 runtime 路径。
- Ruler / Judgment 是否已有可执行 runner。
- Ruler / Judgment 当前是纯 YAML Spec、Prompt Builder、Agent Skill 还是模型调用模块。
- 当前 provider / transport 接口。
- 当前测试框架。
- 当前模块版本选择方式。

以当前仓库真实实现为准。

---

# 2. 前置依赖门禁

开始本任务前，必须验证上一阶段“分层 Outline 入库与解析 MVP”已经真实完成。

至少验证：

- `series / volume / chapter / scene` 四级 Outline schema 存在。
- Outline 文档能够 validate。
- Outline 能够按 story / timeline / volume / chapter / scene 精确检索。
- 能获取有序 Outline Stack。
- 能 resolve 为 `resolved_outline_contract`。
- 每条解析后约束具有 `source_trace` 或等价 provenance。
- `forbidden_reveals` 与 `must_not_happen` 不因下层缺省消失。
- dry-run 与幂等测试存在并通过。
- Outline 只进入当前 story DB。
- runtime contract 不进入正式 Outline 索引。

先运行上一阶段新增测试和真实 CLI smoke test。

如果上述能力不存在或测试失败：

```text
STOP
```

不得在本任务中一边修 Outline MVP，一边继续接 Ruler/Judgment。

最终报告应写：

```text
Blocked by Outline MVP
```

并列出缺失能力或失败测试。

---

# 3. 开始前必须阅读的真实文件

先定位并读取：

```text
D:\Novel\AGENTS.md                                    # 若存在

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
```

并搜索整个仓库中与以下术语有关的实现：

```text
pipeline
ruler
judgment
execution_contract
generation_plan
writing_context
resolved_outline_contract
runtime/current-task
provider
transport
agent
model
prompt
response parser
schema
validation
workspace violation
```

必须读取当前已启用模块：

```text
D:\Novel\novel-rag\shared\rules\active\global\ruler-global-v1.0.yaml
D:\Novel\novel-rag\shared\rules\active\global\ruler-narrative-information-disclosure-v1.0.yaml
D:\Novel\novel-rag\shared\judgment\active\global\judgment-global-v1.1.yaml
D:\Novel\novel-rag\shared\registry\module-defaults.yaml
D:\Novel\novel-rag\shared\registry\version-map.yaml
D:\Novel\novel-rag\stories\overturned-world-fujimaru\registry\module-map.yaml
```

如版本已经变化，读取当前 active 版本，不得强行回退到上述文件名。

读取现有测试与工具：

```text
D:\Novel\novel-rag\stories\overturned-world-fujimaru\retrieval-tests.yaml
D:\Novel\scripts\run_retrieval_tests.py
D:\Novel\scripts\verify_multi_story_isolation.py

D:\Novel\tests\test_chunking.py
D:\Novel\tests\test_index.py
D:\Novel\tests\test_scaffold.py
D:\Novel\tests\test_validation.py
```

同时读取上一阶段新增的所有：

```text
outline parser
outline validator
outline import
outline stack
outline resolver
outline tests
outline CLI docs
```

---

# 4. 基线事实表

编码前，在内部形成并保留以下事实表：

```yaml
baseline:
  workspace_root:
  cli_entry:
  cli_framework:

  outline:
    schema_location:
    stack_function:
    resolve_function:
    runtime_output:
    source_trace_shape:
    cli_commands:
    tests:

  ruler:
    active_specs:
    story_overrides:
    module_selection:
    executable_runner:
    input_builder:
    output_parser:
    output_validator:
    provider_boundary:

  judgment:
    active_specs:
    story_overrides:
    module_selection:
    executable_runner:
    input_builder:
    output_parser:
    output_validator:
    provider_boundary:

  runtime:
    layout:
    current_task_policy:
    artifact_writer:
    atomicity:
    cleanup_policy:

  retrieval:
    story_db_resolution:
    exact_metadata_query:
    cross_story_guard:

  tests:
    framework:
    baseline_command:
    retrieval_command:
    isolation_command:
```

先运行全部现有测试并记录基线。

若基线有失败：

- 区分既有失败与本次引入失败。
- 不得为使测试变绿修改无关代码。
- 本任务新增测试必须通过。
- 最终报告不得把既有失败隐藏掉。

---

# 5. 本次 Planning Pipeline 的唯一职责

实现一个可重复调用的 planning pipeline。

输入：

```yaml
planning_request:
  story_id:
  timeline_id:
  arc:
  volume:
  chapter:
  scene:
  task_type:
  scene_types:
  start_point:
  end_point:
  target_length:
  output_mode:
  user_request:
```

输出：

```yaml
planning_result:
  task_identity:
  outline_stack:
  resolved_outline_contract:
  ruler_input:
  execution_contract:
  writing_context:
  judgment_input:
  generation_plan:
  validation:
  provenance:
```

正常执行顺序固定为：

```text
1. 校验写作坐标与作品/世界线
2. 精确检索 Outline Stack
3. resolve Outline
4. 检索 Ruler 所需最小资料
5. 构造 ruler_input
6. 执行 Ruler
7. 校验 execution_contract
8. 构造 writing_context
9. 检索 Judgment Spec
10. 构造 judgment_input
11. 执行 Judgment
12. 校验 generation_plan
13. 写 runtime 或输出 stdout
14. STOP_BEFORE_GENERATOR
```

任何实现都不得：

```text
resolve 后直接生成 generation_plan
跳过 Ruler
用原始 Outline 绕过 resolved contract
让 Judgment 重新裁决资料优先级
调用 Generator
生成正文
```

---

# 6. 写作坐标与真实验收坐标

当前仓库清单显示正式 History 曾推进到：

```text
volume-04 / chapter-017
```

但该清单可能已经过时。

真实运行时必须：

1. 读取 registry、current state 和最新正式 History。
2. 确认当前最后一个正式章节。
3. 若当前仍止于第四卷第十七章，则“战后修正期”使用：

```yaml
volume: 4
chapter: 18
```

4. 如果仓库已经推进到其他坐标，不得继续硬编码 4/18。
5. 不允许只凭文件名最大值判断剧情坐标；应使用现有 registry/state/history 规则。
6. 无法唯一确认时，真实 CLI 必须要求显式指定 volume/chapter。

本任务的测试 fixture 可以固定使用：

```yaml
story_id: outline-pipeline-fixture
timeline_id: main
volume: 4
chapter: 18
```

生产验收与 fixture 验收必须分开报告。

---

# 7. Outline Stack 接线

## 7.1 只能调用上一阶段的正式能力

Planning Pipeline 必须调用上一阶段已有的：

```text
get_outline_stack(...)
resolve_outline_contract(...)
```

或仓库中的真实等价函数。

禁止：

- 在 planning service 中复制一份 Outline 检索逻辑。
- 在 Ruler input builder 中重新读取四级文件并自行合并。
- 通过向量相似度猜测当前卷纲或章节纲。
- 在未命中 volume 时使用其他 volume。
- 在未命中 chapter 时使用标题相似的其他 chapter。
- 在缺 scene 时伪造持久化 scene outline。

## 7.2 允许缺少 scene outline

章节级 Planning Request 不要求存在持久化 scene outline。

合法 Stack 可以是：

```text
series
volume
chapter
```

此时：

- `missing_levels` 可以包含 `scene`。
- resolve 仍应成功。
- Ruler 仍应运行。
- Judgment 可以在 `generation_plan` 中动态拆分场景。
- 动态场景只属于 runtime generation_plan。
- 不得把 Judgment 拆出的场景写回 `outline/scenes/`。

## 7.3 volume 与 series 必须真实参与

对于完整章节验收：

- 总纲必须出现在 Stack 来源中。
- 当前卷纲必须出现在 Stack 来源中。
- 当前章节细纲必须出现在 Stack 来源中。
- scene outline 可以缺失。

不得仅证明“Stack 返回了路径”。

必须证明上层内容进入了后续输入：

```text
series constraint/node
→ resolved_outline_contract
→ ruler_input
→ execution_contract provenance

volume constraint/node
→ resolved_outline_contract
→ ruler_input
→ execution_contract provenance

chapter node
→ resolved_outline_contract
→ ruler_input
→ execution_contract / Judgment coverage
```

若生产故事当前没有 active volume outline：

- 不得临时编造一个生产卷纲。
- 生产 real-run 标记为 `blocked_missing_volume_outline`。
- 使用隔离测试 story 的 volume fixture 完成自动化集成测试。
- 最终报告明确区分 fixture 通过与生产卷纲缺失。

---

# 8. resolved_outline_contract 是唯一大纲入口

Ruler 只能接收：

```text
resolved_outline_contract
```

不能同时接收未经 resolve 的四层原始 Outline 正文，以免 Ruler再次自行合并。

`ruler_input` 中大纲部分应为：

```yaml
outline_contract:
  contract_id:
  identity:
  stack:
  inherited_goals:
  must_happen:
  must_preserve:
  should_happen:
  may_happen:
  must_not_happen:
  required_events:
  required_order:
  required_dialogue:
  required_images:
  required_reveals:
  forbidden_reveals:
  character_changes:
  relationship_changes:
  required_result:
  opening_state:
  ending_state:
  future_hooks:
  unresolved_nonblocking:
  override_log:
  source_trace:
```

以真实 `resolved_outline_contract` schema 为准，不得创建不兼容的平行 schema。

如果旧 Ruler input 仍使用：

```yaml
outline_contract:
  opening_state:
  required_events:
  ...
```

应实现明确 adapter，将 resolved contract 映射进去。

Adapter 必须：

- 保留上层继承结果。
- 保留禁止项。
- 保留 source trace。
- 不把 `should_happen` 自动升级为 `must_happen`。
- 不丢失普通 chapter nodes。
- 不把 runtime plan 字段混入 outline contract。
- 不读取原始文件进行二次解释。

---

# 9. Ruler 输入构建

Ruler 输入至少包含：

```yaml
ruler_input:
  user_request:
  task_scope:
  story_identity:
  outline_contract:
  current_state:
  relevant_history:
  canon_constraints:
  retrieved_rules:
  style_requirements:
  relevant_feedback:
  provenance:
```

本任务仍需遵守“最小必要资料”原则。

## 9.1 current_state

只读获取：

- 当前时间。
- 当前地点。
- 主要人物位置。
- 身体状态。
- 当前目标。
- 当前关系。
- 已知/未知/错误认知。
- 未解决冲突。

不得因为本章大纲描述未来变化而提前修改这些状态。

## 9.2 relevant_history

只读获取：

- 上一章结尾。
- 当前断点前最近场景。
- 主要人物最近互动。
- 当前事件直接前置。

禁止把整部 History 注入 Ruler。

## 9.3 canon_constraints

只检索与本章节点直接相关的：

- 角色。
- 能力。
- 地点。
- 阵营。
- 关系。
- 世界规则。
- 禁止结果。

## 9.4 rules

通过现有 module map 与 active version 规则获取：

- 全局 Ruler Rule。
- 当前故事 Rule。
- 当前 timeline Rule。
- task-specific Rule。
- scene-specific Rule。
- information disclosure Rule。
- exceptions。

默认排除：

```text
deprecated
archived
draft
其他 story
其他 timeline
```

## 9.5 Style 与 Feedback

Ruler 只接收裁决所需的摘要。

不得把全部文风样例或全部 feedback 塞进 Ruler。

---

# 10. Ruler 执行边界

## 10.1 优先复用现有 runner

如果仓库已有：

```text
Ruler runner
Agent executor
Prompt runner
Model transport
Response parser
```

必须接入它。

不得为了本任务创建第二套 provider 或模型调用系统。

## 10.2 如果只有 Ruler Spec，没有可执行 runner

如果仓库真实情况是：

```text
只有 YAML Rule/Prompt Spec
没有可调用的 Ruler execution boundary
```

则本任务可以实现最小的通用 planning execution boundary，但必须满足：

- provider-neutral。
- 复用现有 transport/parser/schema 组件；若完全不存在，保持最小。
- Ruler 与 Judgment 共用同一执行接口。
- 测试可注入 fake executor。
- 生产模式不能悄悄使用 fake。
- 不得把规则硬编码成大量 Python if/else 来冒充 Ruler。
- 不得在代码中手写“战后修正期”的 execution_contract。
- 不得因为 Codex 当前正在执行任务，就把一次性的人工生成结果当成可复用 Pipeline。

建议接口仅为等价示例：

```python
class PlanningStageExecutor(Protocol):
    def run(
        self,
        stage: Literal["ruler", "judgment"],
        system_spec: str,
        payload: Mapping[str, object],
        output_schema: Mapping[str, object],
    ) -> Mapping[str, object]:
        ...
```

真实代码风格服从仓库。

## 10.3 测试后端与真实后端

允许：

- 单元测试使用 deterministic fake。
- parser 测试使用固定 response fixture。
- 错误测试模拟 malformed output、timeout、workspace violation。

不允许：

- 仅 fake 测试通过便声称“真实 Ruler/Judgment 已验收”。
- 生产 CLI 默认选择 fake。
- fake 根据 fixture 文件名返回预制结果。
- fake 跳过 schema validation。

真实模型/Agent 验收不可用时，最终状态必须是：

```text
代码接线完成
结构化集成测试通过
真实执行验收阻塞
```

不能写“全部完成”。

---

# 11. execution_contract 兼容与增强

现有规范的核心结构为：

```yaml
execution_contract:
  identity:
    story_id:
    timeline_id:
    volume:
    chapter:
    scene:

  task:
    start_point:
    end_point:
    target_length:
    output_mode:

  must_happen:
    -

  must_preserve:
    -

  must_not_happen:
    -

  forbidden_reveals:
    -

  canon_limits:
    -

  character_limits:
    -

  continuity_limits:
    -

  active_generation_rules:
    -

  active_style_rules:
    -

  allowed_inventions:
    -

  unresolved_but_nonblocking:
    -

  blocking_unknowns:
    -

  exception_permissions:
    -

  authority_notes:
    -
```

不得破坏现有下游字段。

为证明 Outline 已正确消费，还必须保留以下等价信息：

```yaml
outline_binding:
  resolved_contract_id:
  stack_sources:
    -
  inherited_constraint_ids:
    -
  chapter_node_ids:
    -
  coverage:
    - outline_node_id:
      ruler_disposition:
      execution_field:
      execution_item_id:
      reason:
      source_trace:
```

如果当前 execution_contract schema 不允许新增字段：

- 使用旁路文件 `execution-contract-provenance.yaml`。
- 或使用已有 provenance / authority_notes 扩展点。
- 不得为了省事丢掉 trace。
- 不得无理由破坏旧消费者。

## 11.1 Ruler 必须做到

- 确认 story/timeline/coordinate。
- 使用 resolved contract，不重新 resolve。
- 保留总纲与卷纲约束。
- 保留 forbidden_reveals。
- 保留 must_not_happen。
- 区分 must / should / may。
- 识别 Canon、History、State 冲突。
- 标记 blocking_unknowns。
- 输出唯一 execution_contract。
- 每个 chapter node 都有明确 disposition。

## 11.2 Ruler 不得做到

- 直接进行 S/A/B/C。
- 分配具体篇幅。
- 设计场景句子。
- 删除大纲硬节点。
- 把所有自然语言 node 自动升级为硬约束。
- 用未来大纲覆盖当前 state。
- 修改任何持久化资料。

---

# 12. execution_contract 校验

新增或扩展 validator。

至少校验：

- identity 与 Planning Request 一致。
- story/timeline 不可变。
- 不含其他作品来源。
- 不含 deprecated source。
- must_not_happen 完整继承。
- forbidden_reveals 完整继承。
- hard override 记录存在。
- blocking_unknowns 类型正确。
- outline_binding 指向当前 resolved contract。
- chapter node coverage 完整。
- 同一 node 不得同时进入 must_happen 与 must_not_happen。
- Ruler 不得输出 S/A/B/C。
- Ruler 不得输出正文。
- Ruler 不得输出 generation_plan。
- source trace 指向真实 Stack 来源。
- 未经允许的字段不得静默丢弃。

校验失败时：

```text
STOP_BEFORE_JUDGMENT
```

不得继续构造 generation_plan。

---

# 13. writing_context 构建

Ruler 成功后构造压缩后的 writing_context。

至少包含：

```yaml
writing_context:
  identity:
  task:

  immediate_previous_scene:
  current_location:
  current_time:
  pov:
  participants:

  character_states:
  relevant_relationships:
  active_conflicts:
  unresolved_foreshadowing:

  required_outline:
  relevant_canon:
  recurring_details:
  dialogue_patterns:
  style_parameters:

  source_index:
```

要求：

- `required_outline` 来自 execution_contract，而不是重新读取 Outline。
- immediate previous scene 来自正式 History。
- 状态全部只读。
- 每项必须与当前章节行为、因果、信息、连续性或表现有关。
- 不注入整部 History。
- 不把总纲全部 raw text 塞入。
- 不把 Ruler 内部推理塞入。
- 不把用户未要求的旁支设定塞入。
- 保留足够 source references 以便调试，但不把内部 trace 当正文素材。

---

# 14. Judgment 输入

Judgment 只能接收：

```yaml
judgment_input:
  execution_contract:
  writing_context:
  outline_contract_summary:
  target_length:
  scene_types:
  judgment_spec:
  provenance:
```

规则：

- `execution_contract` 是最高执行合同。
- `outline_contract_summary` 只用于节点映射与 provenance，不得绕过 Ruler 恢复被裁决掉的内容。
- Judgment 不重新判断资料版本。
- Judgment 不重新处理 Canon 冲突。
- Judgment 不重新 resolve Outline。
- Judgment 不读取其他 story/timeline。
- Judgment Spec 通过 active module map 精确选择。
- generation_plan 只属于 runtime。

---

# 15. Judgment 的节点覆盖协议

“战后修正期”章节细纲含 10 个编号节点。

Planning Pipeline 必须建立明确的 node coverage。

每一个输入 chapter node 必须有一个且仅有一个主 disposition：

```text
expanded
preserved
compressed
merged
deferred
deleted
blocked
```

规则：

- `merged` 必须指出 merge target。
- `compressed` 必须保留 required effect。
- `deferred` 只能在 Outline 或 Ruler 明确允许延后时使用。
- `deleted` 只能用于明确 optional/may/C 级节点，并必须说明不影响因果的理由。
- `blocked` 必须来自 blocking unknown 或冲突。
- `should_happen` 的章节编号节点不得静默 deleted。
- `must_happen` 不得 deleted/deferred。
- 本次“战后修正期”真实验收要求 10 个节点全部进入本章计划；允许合并或压缩，不允许丢失、延后或删除。

建议 generation_plan 或 provenance sidecar 包含：

```yaml
outline_coverage:
  expected_node_count: 10
  covered_node_count: 10

  nodes:
    - outline_node_id:
      source_order:
      source_text:
      disposition:
      plan_scene_id:
      plan_node_ids:
        -
      merge_target:
      importance:
      treatment:
      required_effect:
      judgment_basis:
      source_trace:
```

如果当前 generation_plan schema 不允许该字段，使用：

```text
generation-plan-provenance.yaml
```

但最终验收必须能够机器检查完整覆盖。

---

# 16. generation_plan 输出

现有规范要求至少包含：

```yaml
generation_plan:
  chapter_core:
    chapter_goal:
    dramatic_question:
    emotional_center:
    information_center:
    primary_character_change:
    required_end_state:

  scene_order:
    -

  scenes:
    - scene_id:
      goal:
      viewpoint:
      opening_state:
      ending_state:
      emotional_curve:

      nodes:
        - node_id:
          event:
          primary_function:
          secondary_functions:
          importance:
          judgment_basis:
          treatment:
          merge_with:
          relative_weight:
          max_sentences:
          max_paragraphs:
          required_effect:
          information_release:
          allowed_detail:
          forbidden_treatment:

  global_budget:
    target_length:
    core_scene_ratio:
    transition_ratio:
    dialogue_ratio:
    description_ratio:

  protected_elements:
    -

  compression_targets:
    -

  deletion_targets:
    -

  style_permissions:
    -

  final_validation_targets:
    -
```

以当前 active Judgment Spec 和真实 validator 为准。

不得为了本任务删除现有字段。

---

# 17. Judgment 必须做到

- 明确 chapter core。
- 对节点标记叙事功能。
- 对节点进行 S/A/B/C 或当前等价分级。
- 主动合并连续、同功能节点。
- 对 B 级设置压缩处理。
- C 级只在允许删除时进入 deletion target。
- 分配相对篇幅而非平均分配。
- 设计情绪曲线。
- 设计信息释放顺序。
- 允许缺少 persistent scene outline 时动态拆场。
- 保留 execution contract 中的硬约束。
- 为每个 source chapter node 建立 coverage。
- 输出 runtime generation_plan。
- 在 Generator 之前停止。

---

# 18. 禁止“平均扩写”的机器验收

不能只靠人眼看 generation_plan。

新增结构化检查，至少满足：

- 10 个节点的 `importance` 不得全部相同。
- 10 个节点的 `treatment` 不得全部相同。
- 10 个节点的 `relative_weight` 不得全部相同。
- 至少存在一个核心/高优先级节点。
- 至少存在一个压缩或合并节点。
- 普通汇报节点不能全部与关系确认、关键真相揭示同权。
- 不允许给 10 个节点机械分配完全相同的 max_sentences/max_paragraphs。
- generation_plan 必须有 chapter_core。
- 允许没有 target_length 时使用相对预算，但仍需存在差异。
- 差异必须有 `judgment_basis`，不能随机制造数字差异。

这只是最低结构检查，不替代语义验收。

---

# 19. “战后修正期”验收夹具

使用以下原始写法建立测试 fixture，不得改写成十个独立 scene outline：

```text
战后修正期：
1.立香等人被传送回迦勒底，报告了情况。
2.奥尔加玛丽总结为第一次和神琦灰交手，称她深不可测。
3.休整期慢慢休整，奥尔加玛丽和爱尔奎特，雅典娜等人研究未来文明的东西，发现了能够操纵时空的悖论引擎，利用资源着手研究。
4.奥尔加玛丽表示收到了一封署名卡莲·奥尔黛西雅的人的信，士郎很惊讶，他觉得卡莲可能在享受废土生活呢。卡莲表示自己的好哥哥把自己忘了，她此时估计已经在某个特异点了。
5.原版神琦灰正面给立香下战书，表示自己的御主纳鲁巴列克才是合格的御主（纳鲁巴列克在录像那里表示很无语），第二特异点需要她过来。
6.士郎很疑惑为什么Alterego言峰士郎和Alterego阿尔托莉雅不能直接进行灵子转移。
7.神琦灰解释自己把这项技术给故尊复现锁死了，同时解释故尊复现为什么会存在：自己因为热爱人类，导致自己自杀，根源过度思念自己产生了故尊复现。
8.并不算刻不容缓，立香和大家选择了休整接近两个月的时间，期间立香和士郎互诉心意：立香表示自己目前想要做的事情是不辜负大家的努力，如果可以就拯救世界，士郎表示自己一直在寻找答案，为什么自己要这样活着。立香说士郎你自己知道你本身就在寻找答案的过程中活了下来不是吗，既然如此就对自己好一点，同时表示自己也是经常有些小错误会犯错的类型，士郎认可立香对自己的总结，在气氛合适的情况下二人确定关系。
9.立香在修正完临行前一周进行英灵召唤，召唤了第一特异点的千子村正（女）作为助力。
10.千子村正一眼就看出来立香和士郎确定关系了，调侃了几句训练去了，准备进发下一个特异点。
```

注：

- fixture 应保留原始 1–10 顺序。
- 不得把长节点 8 拆成多个独立 Outline node，除非 parser 只生成可追踪 subclauses 且父节点仍保留。
- 括号与专有名词不得丢失。
- 此 fixture 不得写入生产 story。
- “纳鲁巴列块”若原始上传中存在笔误，测试 fixture 可以保留原文版本用于 round-trip；标准化示例不能悄悄修改生产输入。若需要修正，应通过显式 fixture variant。

---

# 20. “战后修正期”语义验收

精确 S/A/B/C 由 Judgment 决定，不要在 Python 里硬编码完整答案。

但真实/语义验收至少检查：

## 20.1 节点完整性

- 节点 1–10 均有 coverage。
- 节点顺序没有无理由颠倒。
- 节点 9 必须在节点 8 之后。
- 节点 10 必须在节点 9 之后或与节点 9 合并为收束。
- 不得把“确定关系”提前到信息揭示与休整铺垫之前。

## 20.2 主次差异

- 节点 8 的“互诉心意并确定关系”不得判为 C。
- 节点 8 应为 S 或 A，且应进入 chapter_core、主要情绪中心或最高权重组之一。
- 节点 7 的故尊复现来源解释不得判为 C。
- 节点 7 必须有明确 information_release 控制。
- 节点 1 和节点 2允许合并为短开场汇报。
- 节点 1 与节点 2不得同时成为全章最高权重。
- 节点 9 与节点 10可以形成结尾行动链。
- 节点 10可以压缩，但不能消失。
- 至少存在一个被压缩/合并的过渡节点。
- 至少存在一个获得明显更多预算的核心节点。

## 20.3 关系变化

execution_contract 必须保留：

```text
立香与士郎在本章确定关系
```

Judgment 必须给该变化留出过程，不得把它压缩成一句状态更新。

但本任务仍然不生成正文，也不提前修改 relationship state。

## 20.4 信息变化

execution_contract 必须保留：

```text
故尊复现来源解释
Alterego 无法直接灵子转移的原因
卡莲来信
神琦灰下战书
```

Judgment 必须区分：

- 已经可以揭示的信息。
- 必须延迟到对应节点的信息。
- 不应在开场汇报时提前说出的信息。

## 20.5 章节收束

generation_plan 应将：

```text
召唤千子村正
→ 千子村正调侃
→ 准备前往下一个特异点
```

作为本章后段或结尾行动链，而不是平均散落在全章。

---

# 21. 总纲与卷纲参与验收

自动化 fixture 必须准备：

```text
series fixture
volume fixture
chapter fixture（战后修正期）
无 scene fixture
```

series fixture 放置唯一测试约束，例如：

```yaml
should_happen:
  - constraint_id: series-fixture-human-choice
    content: 立香的长期成长方向必须保留“为身边的人前进且不辜负他人付出”
```

volume fixture 放置唯一测试约束，例如：

```yaml
should_happen:
  - constraint_id: volume-fixture-rest-and-next-expedition
    content: 本卷阶段从战后修正过渡到第二特异点准备，不能在本章直接进入下一个特异点
```

这些 marker 只能用于隔离测试 story，不得写入生产 story。

验收链：

```text
series marker
→ Stack
→ resolved contract
→ ruler_input
→ execution_contract source trace

volume marker
→ Stack
→ resolved contract
→ ruler_input
→ execution_contract source trace

chapter 10 nodes
→ Stack
→ resolved contract
→ execution_contract coverage
→ generation_plan coverage
```

如果任一 marker 在 Ruler 输入后丢失，集成测试失败。

---

# 22. scene outline 缺失验收

完整 fixture 中不创建 scene outline。

Planning Request 以章节为范围：

```yaml
scene: null
```

或按真实 API 的等价表示。

必须满足：

- Stack 中只有 series / volume / chapter。
- `missing_levels` 明确包含 scene 或不要求 scene。
- resolve 成功。
- execution_contract 成功。
- Judgment 根据 10 个 chapter nodes 动态生成一个或多个 runtime scenes。
- generation_plan 的 scenes 不写回 `outline/scenes/`。
- runtime scenes 具有稳定本次 task 内 ID。
- 再次运行相同输入时，若模型输出可非确定，至少 coverage 与 schema 保持合法；测试 fake 必须稳定。

---

# 23. Runtime 产物

复用现有 runtime 结构。

推荐产物：

```text
runtime/current-task/
├── planning-request.yaml
├── outline-stack.yaml
├── resolved-outline-contract.yaml
├── retrieved-context.yaml
├── ruler-input.yaml
├── execution-contract.yaml
├── execution-contract-provenance.yaml      # 仅 schema 不允许内嵌时
├── writing-context.yaml
├── judgment-input.yaml
├── generation-plan.yaml
├── generation-plan-provenance.yaml         # 仅 schema 不允许内嵌时
└── planning-validation.yaml
```

真实路径按当前 layout 实现调整。

要求：

- 所有文件 `status: runtime` 或等价标记。
- 不进入默认 RAG。
- 不写 shared.db。
- 不写 story.db。
- 不覆盖 Outline。
- runtime 写入采用原子写。
- 失败时不留下标记为 success 的半成品。
- 可保留失败报告，但必须标记 stage 与 failure。
- 不输出或持久化隐藏链式推理。
- 只保留可审计的裁决结果、理由摘要、source trace 和结构化产物。

## 23.1 stdout 与 runtime 模式

支持：

- 默认只输出摘要/路径。
- `--stdout` 或等价方式输出完整结构化结果。
- `--write-runtime` 或现有等价方式写 runtime。
- `--dry-run` 只构造输入计划，不调用真实模型、不写 runtime。
- 不得让 dry-run 意外消耗模型额度。

---

# 24. CLI 能力

通过现有 `novel_rag.cli` 或现有主 CLI 接入。

需要提供等价能力：

```text
planning inspect
planning run
planning validate
```

如现有 CLI 采用其他命名风格，以真实风格为准。

## 24.1 inspect

只读构造并输出：

```text
task identity
Outline Stack
resolved_outline_contract
retrieval plan
active Ruler/Judgment module versions
预计 runtime targets
```

不得：

- 调用模型。
- 写 runtime。
- 修改索引。
- 消耗额度。

## 24.2 run

执行至 generation_plan：

```text
resolve
→ Ruler
→ Judgment
→ validate
→ STOP_BEFORE_GENERATOR
```

必须有明确停止标记：

```yaml
next_stage: generator
generator_executed: false
```

## 24.3 validate

校验已存在 runtime planning artifacts：

- contract schemas。
- provenance。
- node coverage。
- no-average checks。
- cross-story isolation。
- no forbidden writes。
- stage order。

不得重跑模型。

---

# 25. Service 层职责

不要把逻辑堆在 CLI。

根据现有代码风格提供等价函数：

```text
build_planning_request(...)
prepare_outline_for_planning(...)
build_ruler_input(...)
run_ruler_stage(...)
validate_execution_contract(...)
build_writing_context(...)
build_judgment_input(...)
run_judgment_stage(...)
validate_generation_plan(...)
run_planning_pipeline(...)
```

职责分离：

- retrieval 不运行模型。
- resolver 不运行 Ruler。
- Ruler 不运行 Judgment。
- validator 不修复输出。
- Judgment 不调用 Generator。
- runtime writer 不做内容裁决。
- CLI 只负责参数、调用、输出与退出码。
- provider/transport 与 pipeline orchestration 分离。
- fake executor 只能通过依赖注入进入测试。

---

# 26. 错误与退出码

使用现有错误体系；若需要扩展，至少区分：

```text
OUTLINE_STACK_NOT_FOUND
OUTLINE_RESOLVE_CONFLICT
RULER_INPUT_INVALID
RULER_EXECUTION_FAILED
RULER_OUTPUT_INVALID
RULER_NODE_COVERAGE_INCOMPLETE
JUDGMENT_INPUT_INVALID
JUDGMENT_EXECUTION_FAILED
JUDGMENT_OUTPUT_INVALID
JUDGMENT_NODE_COVERAGE_INCOMPLETE
JUDGMENT_AVERAGE_WEIGHTING
CROSS_STORY_RETRIEVAL
FORBIDDEN_PERSISTENT_WRITE
WORKSPACE_VIOLATION
STOP_BEFORE_GENERATOR
```

要求：

- 错误结构化。
- 包含 stage。
- 包含 retryable。
- 包含安全的 source IDs。
- 不输出隐藏思维过程。
- 不因 Ruler 失败继续 Judgment。
- 不因 Judgment 失败调用 Generator。
- 失败不得修改正式资料。

---

# 27. 单元测试

复用现有测试框架。

可新增：

```text
tests/test_planning_pipeline.py
tests/test_ruler_input_builder.py
tests/test_execution_contract_validation.py
tests/test_judgment_input_builder.py
tests/test_generation_plan_validation.py
tests/test_planning_runtime.py
```

具体文件按仓库风格决定。

必须覆盖：

## 27.1 Outline bridge

- 精确调用现有 Stack。
- 精确调用现有 resolve。
- 不复制 resolve 逻辑。
- series/volume/chapter source trace 进入 ruler_input。
- scene 缺失仍能继续。
- hard conflict 停止在 Ruler 前。

## 27.2 Ruler input

- story/timeline/coordinate 一致。
- current state 只读。
- relevant history 最小化。
- active Rule 选择正确。
- deprecated Rule 排除。
- resolved contract 是唯一 Outline 入口。
- 10 个 chapter node 可追踪。

## 27.3 Ruler stage

- valid output。
- malformed output。
- timeout。
- provider failure。
- workspace violation。
- blocking unknown。
- node coverage 缺失。
- forbidden reveal 丢失。
- must_not_happen 丢失。
- 不输出 S/A/B/C。
- 不触碰正式资料。

## 27.4 writing_context

- 来自 execution_contract。
- 不重新读取原始 Outline 进行裁决。
- 不注入整部 History。
- 不混入其他 timeline。
- immediate previous scene 正确。
- 未来 relationship change 不提前进入 current state。

## 27.5 Judgment stage

- valid generation_plan。
- 10 节点全覆盖。
- merge mapping。
- compression mapping。
- importance 至少两级。
- treatment 至少两种。
- relative weight 非全相同。
- blocking output。
- malformed output。
- 未调用 Generator。
- generation_plan 不进入索引。

## 27.6 Runtime

- success 产物完整。
- Ruler 失败时无 Judgment 成功文件。
- Judgment 失败时无 success marker。
- 原子写入。
- dry-run 零写入。
- runtime 不索引。
- repeated run 按现有 task policy 处理。
- 正式目录 hash 不变。

---

# 28. Deterministic Fake 的限制

测试 fake 只用于验证接线、schema、失败传播和 provenance。

Fake 必须：

- 根据输入 contract/node IDs 构造输出。
- 覆盖所有输入 node。
- 不通过 fixture 文件名分支。
- 不直接读取生产文件。
- 能配置 malformed / timeout / conflict。
- 经过与真实输出完全相同的 validator。

Fake 不得承担：

- 最终语义 Judgment 验收。
- 证明真实模型会正确分级。
- 生产默认执行。

测试报告必须将：

```text
deterministic integration
real stage execution
```

分开列出。

---

# 29. 真实/Agent 语义验收

如果仓库已有可用真实执行入口，使用它跑一次“战后修正期”。

必须保存：

```text
execution_contract
generation_plan
validation report
```

不得生成正文。

真实验收检查：

- series 约束参与。
- volume 约束参与。
- 10 个 chapter nodes 全覆盖。
- scene outline 缺失仍成功。
- 节点 8 为 S/A 且获得核心预算。
- 节点 7 非 C，并有信息释放控制。
- 节点 1/2 至少一个被压缩或二者合并。
- 节点 9/10形成收束行动链。
- 不是 10 节点平均预算。
- Generator 未执行。
- 正式 History/State/Outline hash 不变。

如果真实执行入口不可用：

- 不得由 Codex 手写 generation_plan 冒充执行结果。
- 最终报告标记该项阻塞。
- 结构化集成测试可以完成，但整体不得声称 real acceptance complete。

---

# 30. 生产故事真实验收策略

本任务不自动把上传样例导入生产故事。

生产 real-run 只在以下条件满足时进行：

- 当前 story/timeline 已确认。
- active series outline 已正式存在。
- active current volume outline 已正式存在。
- “战后修正期”chapter outline 已经通过上一阶段正式导入。
- 用户当前写作坐标唯一。
- 无 Outline hard conflict。

若缺少任一项：

```text
skip production mutation
```

改用隔离 fixture 完成代码验收，并在最终报告列出：

```yaml
production_acceptance:
  status: blocked
  missing:
    -
```

不得为了跑通验收而把 fixture 写入：

```text
stories/overturned-world-fujimaru/
```

---

# 31. 正式资料零修改验证

在 planning run 前，对以下目录建立 manifest：

```text
history
character-state
world-state
canon
outline
```

manifest 至少包含：

```text
relative path
file size
content hash
```

执行：

```text
inspect
fake integration run
real run（若可用）
validate
```

再次生成 manifest。

要求完全一致。

同时验证：

- story DB 未因 planning output 改变。
- shared DB 未因 planning output 改变。
- runtime 目录允许变化。
- test fixture 目录允许变化。
- 文档更新允许变化。
- 代码和测试文件允许变化。

若正式资料发生任何变化：

```text
FAIL
```

并恢复到执行前状态。

---

# 32. Retrieval 与多作品隔离测试

复用现有：

```text
scripts/run_retrieval_tests.py
scripts/verify_multi_story_isolation.py
```

新增或扩展案例：

- Planning Request A 只使用 story A Outline。
- Ruler input A 不含 story B trace。
- Judgment input A 不含 story B state/history/canon。
- 相同 volume/chapter/title 在两部作品中不串。
- 相同角色名不导致跨 story retrieval。
- main timeline 不召回 alternate。
- deprecated Rule/Judgment Spec 不生效。
- story-specific module map 覆盖 global default 时选择正确。
- planning failure 不 fallback 到其他 story。

不得另造第二套 isolation runner。

---

# 33. 文档更新

完成后更新：

```text
novel-rag/ARCHITECTURE.md
novel-rag/WORKFLOW.md
```

至少记录：

- Planning Pipeline 的阶段边界。
- resolved_outline_contract 是唯一 Outline 输入。
- Ruler 与 Judgment 的职责分界。
- execution_contract schema 与 provenance。
- writing_context。
- generation_plan schema 与 coverage。
- scene outline 缺失行为。
- STOP_BEFORE_GENERATOR。
- runtime 产物。
- inspect/run/validate 真实 CLI。
- fake 与 real execution 的区别。
- 错误与退出码。
- 测试命令。
- 正式资料零修改保证。

若需要更新 Skills，只做最小接口同步，不扩写 Generator/Audit。

---

# 34. 推荐实施顺序

## 阶段 A：前置门禁与基线

- 验证 Outline MVP。
- 读取真实 Pipeline 与模块。
- 运行现有测试。
- 建立正式资料 manifest。

验收：

```text
前置能力真实存在，基线已知
```

## 阶段 B：Planning Request 与 Outline Bridge

- 定义 Planning Request。
- 调用现有 Stack/resolve。
- 构造 resolved contract adapter。
- 保留 provenance。

验收：

```text
series/volume/chapter 可追踪进入 Ruler input
```

## 阶段 C：Ruler Stage

- 模块选择。
- input builder。
- executor bridge。
- output parser。
- validator。
- node coverage。

验收：

```text
唯一 execution_contract，未进入 Judgment 前已通过校验
```

## 阶段 D：Writing Context

- 最小 History。
- 当前 State。
- relevant Canon。
- active conflict/relationship/knowledge。
- 只读。

验收：

```text
可供 Judgment 使用，不重做 Ruler
```

## 阶段 E：Judgment Stage

- active Judgment Spec。
- input builder。
- executor bridge。
- generation_plan validator。
- outline coverage。
- no-average checks。

验收：

```text
10 节点全部有 disposition，预算有主次
```

## 阶段 F：Runtime 与 CLI

- inspect。
- run。
- validate。
- 原子 runtime 写入。
- STOP_BEFORE_GENERATOR。

验收：

```text
CLI 可重复执行，Generator 永不运行
```

## 阶段 G：自动化与真实验收

- fake integration。
- error paths。
- isolation。
- fixture “战后修正期”。
- real execution（若可用）。
- 正式资料 hash 对比。
- 文档。

验收：

```text
接线、结构、语义、隔离与零写入分别有证据
```

---

# 35. 最终验收场景

必须实际运行，不得只写测试。

## 场景 1：完整三级 Stack，无 scene

```text
series + volume + chapter
```

结果：

- resolve 成功。
- Ruler 成功。
- Judgment 成功。
- runtime scenes 生成。
- persistent scene outline 未创建。

## 场景 2：总纲 marker 透传

series 唯一 marker 能追踪到 execution_contract。

## 场景 3：卷纲 marker 透传

volume 唯一 marker 能追踪到 execution_contract。

## 场景 4：十节点覆盖

`expected=10`、`covered=10`，无 silent drop。

## 场景 5：非平均分配

importance、treatment、weight 存在合理差异。

## 场景 6：关系核心

节点 8 为 S/A，不被压缩成状态摘要。

## 场景 7：信息释放

节点 7 非 C，具有 information_release。

## 场景 8：合并与压缩

节点 1/2 或 9/10至少形成一组合并/压缩处理。

## 场景 9：Ruler 输出非法

Pipeline 停在 Ruler，不运行 Judgment。

## 场景 10：Judgment 输出非法

Pipeline 停在 Judgment，不运行 Generator。

## 场景 11：Outline hard conflict

Pipeline 停在 resolve，不运行 Ruler。

## 场景 12：跨 story/timeline

无资料串入。

## 场景 13：dry-run

不调用模型、不写 runtime、不修改 DB。

## 场景 14：正式资料保护

History/State/Canon/Outline manifest 前后一致。

## 场景 15：真实执行

可用则运行并单独报告；不可用则明确 blocked。

---

# 36. 完成定义

全部满足才可以称为“Planning Pipeline 接线完成”：

- [ ] Outline MVP 前置测试通过。
- [ ] Planning Request schema。
- [ ] 精确调用 Outline Stack。
- [ ] 精确调用 resolve。
- [ ] resolved contract 是 Ruler 唯一 Outline 入口。
- [ ] series/volume/chapter provenance 保留。
- [ ] scene outline 缺失可运行。
- [ ] Ruler input builder。
- [ ] active Ruler module selection。
- [ ] Ruler executor boundary。
- [ ] execution_contract validator。
- [ ] execution_contract node coverage。
- [ ] writing_context builder。
- [ ] active Judgment module selection。
- [ ] Judgment executor boundary。
- [ ] generation_plan validator。
- [ ] generation_plan node coverage。
- [ ] no-average structure checks。
- [ ] 10 个“战后修正期”节点全部覆盖。
- [ ] 节点 8 获得 S/A 处理。
- [ ] 节点 7 有信息释放控制。
- [ ] 至少一个合并/压缩节点。
- [ ] runtime artifacts 不索引。
- [ ] STOP_BEFORE_GENERATOR。
- [ ] Generator 未执行。
- [ ] 未生成正文。
- [ ] 未运行 Audit/Reviser。
- [ ] 未更新 History。
- [ ] 未更新 Character State。
- [ ] 未更新 World State。
- [ ] 未修改生产 Outline。
- [ ] 多 story/timeline 隔离。
- [ ] inspect 不调用模型。
- [ ] dry-run 不调用模型且零写入。
- [ ] fake 与 real 结果分开报告。
- [ ] 真实执行若不可用，明确标记 blocked。
- [ ] ARCHITECTURE/WORKFLOW 更新。
- [ ] 全部新增测试通过。
- [ ] 没有把基线失败伪装成本次成功。

---

# 37. 最终回复格式

完成仓库修改后，只输出：

```markdown
## 完成摘要

## 前置 Outline MVP
- 状态：
- 实际命令：
- 结果：

## 修改文件
- path：作用

## 实际 Planning CLI
```text
真实命令
```

## Pipeline 阶段
```text
实际阶段与停止点
```

## 测试结果
- 单元测试：
- Retrieval：
- 多作品隔离：
- Dry-run：
- 正式资料零修改：

## 战后修正期验收
- 实际坐标：
- Stack：
- 总纲参与：
- 卷纲参与：
- 章节节点覆盖：
- scene outline 缺失：
- 主次差异：
- 节点 7：
- 节点 8：
- 节点 1/2：
- 节点 9/10：
- Generator executed：false

## 真实执行
- 状态：passed | blocked | failed
- 后端：
- 证据：
- 阻塞原因：

## 未解决问题
- 无
```

若任一核心项未完成，必须写：

```text
未完成
```

不得把以下情况描述为完成：

- 只写了代码但没跑测试。
- 只用 fake 跑通却没有说明。
- 手工编写了一份 generation_plan。
- Generator 被意外调用。
- 正式资料发生修改。
- 缺少卷纲却声称生产三级 Stack 已验收。
- real execution 被 workspace violation 阻塞却声称通过。
