---
name: codex-goal-generator-spec-foundation
description: 在 D:\Novel 现有小说 RAG 工程中正式落地可检索、可选择、可验证、可供后续真实 Executor 执行的 Generator Spec；只实现 Generator 规范、接口、运行时合同与结构化验证，不接入正文正式回写。
mode: goal
workspace: D:\Novel
---

# Goal：Generator Spec 正式落地

在当前 `D:\Novel` 工程中正式建立：

```text
novel-rag/shared/generator/
```

使现有 Planning Pipeline 输出的：

```text
execution_contract
+ generation_plan
+ writing_context
```

能够被转换为唯一、版本明确、可审计的 `generator_input`，并按照：

```text
低修辞骨架稿
→ 受控文风渲染稿
```

执行。

本任务的重点是把 Generator 从“文档中的理论规范”落地为：

```text
持久化 Generator Spec
+ 模块选择
+ 输入合同
+ 两阶段输出合同
+ 节点覆盖与预算验证
+ runtime 文件规范
+ CLI/Service 接口
+ 自动化测试
```

本任务不负责接入新的模型供应商，也不负责正式回写正文。

---

# 1. 工作区与硬边界

## 1.1 所有写入仅限

```text
D:\Novel
```

所有目标路径必须在写入前进行绝对路径规范化和工作区边界校验。

禁止写入：

- 用户目录。
- 系统临时目录。
- 其他磁盘。
- `D:\Novel` 的父目录。
- 通过符号链接、junction 或相对路径逃逸工作区。

## 1.2 本次允许修改

按真实仓库结构，允许最小修改：

```text
D:\Novel\novel_rag\
D:\Novel\novel-rag\shared\generator\
D:\Novel\novel-rag\shared\templates\
D:\Novel\novel-rag\shared\registry\
D:\Novel\novel-rag\ARCHITECTURE.md
D:\Novel\novel-rag\WORKFLOW.md
D:\Novel\tests\
D:\Novel\scripts\
```

如现有模块选择或索引注册需要，也可最小更新：

```text
novel-rag/registry/
novel-rag/shared/registry/module-defaults.yaml
novel-rag/shared/registry/version-map.yaml
stories/<story_id>/registry/module-map.yaml
```

## 1.3 本次禁止修改

不得修改生产资料内容：

```text
novel-rag/stories/<story_id>/canon/
novel-rag/stories/<story_id>/history/
novel-rag/stories/<story_id>/outline/
novel-rag/stories/<story_id>/character-state/
novel-rag/stories/<story_id>/world-state/
```

不得实现：

- Ruler 重新设计。
- Judgment 重新设计。
- Outline 重新解析。
- Audit Spec。
- 自动修订。
- 正式章节确认。
- History 回写。
- State 回写。
- Outline 完成标记。
- Feedback 晋升。
- approved-samples 管理界面。
- 前端。
- 流式生成。

第一版坚持：

```text
非流式
单事务
完整生成后返回
```

## 1.4 持久化与 Runtime 隔离

进入正式 RAG：

- Generator Spec。
- Generator 模块 manifest。
- 两阶段执行协议。
- 输入输出 schema。
- 对话、动作、情绪、说明协议。
- 场景专项 Generator Spec。
- 版本、选择与验证规则。

不得进入正式 RAG：

- `generator_input`。
- `skeleton-draft.md`。
- `rendered-draft.md`。
- 节点覆盖映射。
- 本次模型输出。
- 未确认正文。
- 错误报告。
- 临时重试结果。

---

# 2. 前置门禁

先验证上一阶段 Planning Pipeline 已真实存在：

```text
Planning Request
→ Outline Stack
→ resolved_outline_contract
→ Ruler
→ execution_contract
→ writing_context
→ Judgment
→ generation_plan
→ STOP_BEFORE_GENERATOR
```

至少确认：

- `execution_contract` 有 schema 与 validator。
- `generation_plan` 有 schema 与 validator。
- `generation_plan` 能追踪 chapter/scene node。
- `writing_context` 是压缩后的最小上下文。
- Planning Pipeline 当前不会调用 Generator。
- runtime 不进入索引。
- 正式资料零修改测试存在。
- fake executor 与 real executor 状态能够区分。

如果上述结构化接口不存在或测试失败：

```text
STOP
Blocked by Planning Pipeline
```

不得在本任务中顺手重做 Planning Pipeline。

允许做的只有：

- 为 Generator 接口补充向后兼容 adapter。
- 为现有结构增加只读 validator。
- 为现有 runtime 增加 Generator 阶段目标路径。

---

# 3. 开始前必须阅读

首先定位并阅读：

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
```

继续定位上一阶段实际新增的：

```text
planning pipeline
planning request
execution_contract validator
generation_plan validator
module selector
runtime writer
executor protocol
error model
```

读取当前已有：

```text
novel-rag/shared/templates/
novel-rag/shared/judgment/
novel-rag/shared/style-audit/
novel-rag/shared/registry/
stories/<story_id>/registry/module-map.yaml
tests/
scripts/run_retrieval_tests.py
scripts/verify_multi_story_isolation.py
```

不要假设：

- Generator 目录已经存在。
- CLI 使用何种框架。
- Spec 如何进入索引。
- module map 的真实 schema。
- 当前版本选择算法。
- executor protocol 的函数签名。
- runtime task 目录如何命名。
- markdown draft 是否已有 envelope/header 格式。
- 当前 fake executor 是否支持 generator stage。

以真实代码为准。

---

# 4. 基线记录

在修改前记录：

```yaml
baseline:
  tests:
  planning_pipeline:
  module_selection:
  shared_index:
  runtime_layout:
  style_audit_selection:
  executor_boundary:
  generator_directory_exists:
  generator_template_exists:
  production_data_manifest:
```

运行全部现有测试。

对以下生产目录建立 manifest：

```text
stories/*/canon
stories/*/history
stories/*/outline
stories/*/character-state
stories/*/world-state
```

manifest 至少包括：

```text
relative_path
size
content_hash
```

任务完成后再次比较，必须完全一致。

---

# 5. Generator 职责边界

Generator 只允许执行：

```text
execution_contract
+ generation_plan
+ writing_context
+ active Generator Specs
+ active Style Audit
+ 少量明确授权的 approved samples
```

Generator 不得：

- 重新 resolve Outline。
- 重新裁决 Canon/History/State/Rule 的优先级。
- 修改 `execution_contract`。
- 修改 `generation_plan`。
- 自己重新给节点分 S/A/B/C。
- 绕过 Judgment 逐条平均扩写大纲。
- 擅自提高 B 级节点预算。
- 让 C 级节点回流。
- 将未经 Judgment 授权的 A 级节点升级为高密度表现。
- 因为检索到某条资料就强行写入正文。
- 新增重大设定、重大反转、关系确认、背叛、死亡、生还或阵营变化。
- 提前揭露 `forbidden_reveals`。
- 让人物知道其 knowledge state 中不存在的信息。
- 输出工作流解释或隐藏链式推理。
- 写入正式 History/State/Outline。

---

# 6. 目录结构

在不破坏现有 shared 模块布局的前提下，落地等价结构：

```text
novel-rag/shared/generator/
├── active/
│   ├── global/
│   │   ├── generator-global-v1.0.yaml
│   │   ├── generator-skeleton-v1.0.yaml
│   │   ├── generator-rendering-v1.0.yaml
│   │   ├── generator-dialogue-v1.0.yaml
│   │   ├── generator-action-v1.0.yaml
│   │   ├── generator-emotion-v1.0.yaml
│   │   └── generator-exposition-v1.0.yaml
│   ├── task-specific/
│   └── scene-specific/
├── deprecated/
├── manifest.yaml
└── README.md
```

若现有 shared 模块采用不同层级，以真实规范调整，但必须保留：

- active/deprecated 隔离。
- global/task/scene scope。
- 唯一 active 版本。
- manifest。
- 可独立检索。
- 可通过 module map 选择。

新增模板：

```text
novel-rag/shared/templates/generator-spec.yaml
```

必要时新增 `generator-input.yaml` 与 output-validation 模板，但避免复制重复 schema。

---

# 7. Generator Spec 元数据与 Schema

至少支持：

```yaml
metadata:
  story_id: shared
  timeline_id: shared
  document_type: generator_spec
  module_type: generator

  generator_id:
  title:
  generator_scope: global | story | timeline | task | scene
  task_type:
  scene_type:

  priority:
  enforcement: mandatory | preferred | advisory

  version:
  status: active | draft | deprecated | archived
  supersedes:

  created_at:
  updated_at:

generator:
  purpose:

  required_inputs:
    -

  preconditions:
    -

  stage:
    type: skeleton | rendering | protocol | master

  applicable_when:
    task_types:
      -
    scene_types:
      -
    importance_levels:
      -
    treatments:
      -

  skeleton_protocol:
    -

  rendering_protocol:
    -

  dialogue_protocol:
    -

  action_protocol:
    -

  emotion_protocol:
    -

  exposition_protocol:
    -

  budget_policy:
  node_coverage_policy:
  style_application_policy:
  output_contract:

  prohibited_actions:
    -

  completion_checks:
    -
```

要求：

- `document_type=generator_spec`。
- `module_type=generator`。
- global shared Spec 不得伪装成 production story。
- story-specific 覆盖进入现有 system-overrides 等价位置。
- 默认只选择 active。
- draft/deprecated/archived 不得默认生效。
- 同一 selector key 不允许多个无法排序的 mandatory active Spec。
- 版本替换禁止无痕覆盖。
- `supersedes` 必须可追溯。
- Spec 不得包含一次性 generation_plan、某章正文或 runtime draft。
- Spec 不得要求覆盖 Ruler/Judgment。
- output contract 必须机器可解析。

---

# 8. Generator 模块选择

复用现有 module map / active version 机制。

选择能力等价于：

```text
global mandatory
+ story override
+ timeline override
+ task-specific
+ scene-specific
+ selected protocol modules
+ explicit exceptions
```

输出：

```yaml
generator_module_selection:
  identity:
  selected:
    - generator_id:
      version:
      scope:
      enforcement:
      source_path:
      reason:
  excluded:
    - generator_id:
      reason:
  conflicts:
    -
```

要求：

- 不使用其他 story/timeline 的模块。
- story override 只能在显式作用域内覆盖 shared。
- deprecated 不选择。
- 同优先级 mandatory 冲突必须停止。
- task_type / scene_type 优先精确 metadata 匹配。
- 不依赖模糊向量猜测。
- 选择结果保留 provenance。

---

# 9. Generator Input Contract

唯一输入：

```yaml
generator_input:
  metadata:
    task_id:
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

  active_generator_specs:
    -

  active_style_rules:
    -

  approved_samples:
    -

  provenance:
    planning_task_id:
    execution_contract_id:
    generation_plan_id:
    module_versions:
      -
    source_ids:
      -
```

硬性要求：

- 缺 `execution_contract`：失败。
- 缺 `generation_plan`：失败。
- 缺 `writing_context`：失败。
- identity 不一致：失败。
- generation_plan validation 未通过：失败。
- execution_contract validation 未通过：失败。
- planning task 状态不是成功：失败。
- hard conflict 未清除：失败。
- 不接受原始 Outline 旁路输入。
- 不接受整部 History。
- approved samples 允许为空。
- Style Audit 缺失时按现有 mandatory 规则失败或明确降级，不得伪造。

---

# 10. 两阶段生成

## 10.1 低修辞骨架稿

目标：

```text
把 generation_plan 变成因果、动作、对白功能、人物判断和场景目标清楚的完整骨架
```

只确保：

- 大纲硬事件完整。
- execution_contract hard constraints 完整。
- generation_plan 节点完整覆盖。
- 节点顺序或合并关系正确。
- 行动与反馈清楚。
- 对话功能清楚。
- 人物判断清楚。
- 场景入口和退出清楚。
- C 级节点不出现。
- B 级节点压缩。
- 没有新增重大设定和关系变化。

默认骨架逻辑：

```text
行动
→ 反馈
→ 判断
→ 新行动
```

禁止：

- 全篇统一加感官或意象。
- 每个动作镜头化。
- 每个段落高张力。
- 提前追求成品文风。
- 华丽措辞掩盖节点缺失。
- 人物卡式介绍。
- RAG 片段拼接。
- 所有节点长度近似相等。

## 10.2 受控文风渲染稿

输入必须是：

```text
已通过 skeleton validator 的骨架稿
+ 原 generator_input
```

只允许强化：

- S 级节点。
- Judgment 明确授权的 A 级节点。
- 重要开场基准。
- 高潮前必要静止。
- 关键结果的直接后果。
- generation_plan 指定的情绪与信息释放位置。

原则上不强化：

- 普通移动。
- 进门、落座、转身。
- 无变化观察。
- 普通寒暄。
- 单纯连接信息的 B 级节点。
- merge/compress 过渡。
- C 级内容。

不得：

- 改变节点顺序。
- 重新拆开已合并节点。
- 新增未授权内心、象征、回忆、重大环境设定。
- 新增关系变化。
- 用无功能动作增加篇幅。
- 让风格规则改变事实或人物认知。

---

# 11. Node Coverage 与预算

每次生成建立 runtime 覆盖映射：

```yaml
draft_coverage:
  task_id:
  stage: skeleton | rendering

  nodes:
    - plan_node_id:
      outline_node_ids:
        -
      importance:
      treatment:
      budget:
      authorization:
      status: covered | merged | compressed | omitted | forbidden
      output_spans:
        - start:
          end:
      actual_size:
      deviations:
        -
      source_trace:
        -
```

要求：

- 每个 plan node 有 disposition。
- C 级只能 `omitted/forbidden`。
- B 级不得未经授权 expanded。
- merged nodes 映射到同一输出 span 或组合段。
- skeleton/rendering 都有 coverage。
- rendering coverage 继承 skeleton。
- 不进入正式 RAG。

预算 validator 至少输出：

```yaml
budget_validation:
  total_target:
  total_actual:
  tolerance:
  by_node:
    - node_id:
      importance:
      planned:
      actual:
      ratio:
      status:
```

必须检测：

- B 节点抢占核心篇幅。
- C 回流。
- merge/compress 膨胀。
- 全部节点近似同权的 `AVERAGE_WEIGHTING`。
- S 核心不可见。
- 未授权 A 强化。

不要求机械百分比切字数，阈值集中配置。

---

# 12. 表现协议

## 12.1 对话

- 对话承担行动、试探、判断、关系或信息功能。
- 不平均分配设定说明。
- 不让人物语气同质。
- 对白符合身份、关系、压力与知识。
- 隐藏信息不得直接说破。
- 关系变化必须有过程。
- 不把全部内心说出口。
- 不重复旁白。
- 不无功能扩写寒暄。
- 保留明确要求的台词核心含义。

## 12.2 动作

- 动作可追踪空间与因果。
- 行动产生反馈，反馈影响判断或下一行动。
- 不连续使用同一无功能动作。
- 战斗服从能力、代价、位置、消耗。
- 关键动作清楚，普通移动压缩。
- 不机械配声音、感官和比喻。
- 上一场景未完成动作必须连续。

## 12.3 情绪

- 情绪来自事件、关系、认知和身体反馈。
- 按 plan 蓄力、升级、释放、收束。
- 不用抽象总结代替过程。
- 不给所有段落加心理。
- 不擅自完成长期成长或关系确认。
- 不无条件暴露隐藏内心。
- B 节点不承担未授权高潮。

## 12.4 信息说明

- 信息只在当前节点需要时进入。
- Canon 是约束，不等于必须展示。
- 不把世界书/人物卡改写成介绍。
- 不一次解释后台真相。
- 不提前揭露 forbidden reveals。
- 区分事实、判断、传闻和误解。
- 服从 POV 与知识状态。
- 不自动重复解释。
- 高信息场景仍推进事件。

---

# 13. 输出合同与 Runtime

`skeleton-draft.md` 与 `rendered-draft.md` 必须有机器可读 envelope 或旁路 metadata：

```yaml
draft_metadata:
  task_id:
  stage: skeleton | rendered
  status: runtime
  story_id:
  timeline_id:
  volume:
  chapter:
  scene:
  execution_contract_id:
  generation_plan_id:
  based_on_skeleton:
  generator_modules:
    -
  style_modules:
    -
  generated_at:
```

正文不能暴露工作流。

复用现有 task runtime，能力等价于：

```text
runtime/<task_id>/
├── planning-request.yaml
├── execution-contract.yaml
├── writing-context.yaml
├── generation-plan.yaml
├── generator-input.yaml
├── generator-module-selection.yaml
├── skeleton-draft.md
├── rendered-draft.md
├── draft-coverage.yaml
├── skeleton-validation.yaml
├── rendering-validation.yaml
└── generator-stage.yaml
```

要求：

- status runtime。
- 不进入 shared.db/story.db。
- 原子写入。
- skeleton 失败不运行 rendering。
- rendering 失败不冒充成功。
- 不写 History/State/Outline。
- 不标记 Outline 完成。
- 不保存隐藏链式推理。

---

# 14. Executor 边界

不创建新的 provider 系统。

如现有 executor 支持 stage，扩展：

```text
generator_skeleton
generator_rendering
```

如当前只能执行 Ruler/Judgment，建立最小兼容接口，供未来真实 Agent/Codex executor 调用。

要求：

- provider-neutral。
- fake 可注入。
- 生产模式不得默认 fake。
- fake 不按 fixture 文件名返回答案。
- fake 必须读取输入并遵守 schema。
- fake 只证明接线与 validator，不证明真实文学语义。
- 不在 Python 中硬编码生产章节正文。
- 不把本次 Codex workflow 人工输出冒充 runtime executor。

真实 executor 不可用时最终写：

```text
Generator Spec 与执行边界完成
结构化 fake 验收通过
真实生成语义验收阻塞
```

---

# 15. CLI 与 Service

通过现有 CLI 接入等价能力：

```text
generator-spec validate
generator-spec select
generator inspect
generator validate-input
generator validate-skeleton
generator validate-rendering
generator run-skeleton
generator run-rendering
```

实际命名服从现有 CLI。

`inspect`：

- 只读。
- 输出 task identity、contract/plan 状态、selected Specs、Style Audit、runtime targets、executor 状态。
- 不调用模型，不写 runtime。

Service 层至少提供等价函数：

```text
select_generator_specs(...)
build_generator_input(...)
validate_generator_input(...)
run_skeleton_stage(...)
validate_skeleton(...)
run_rendering_stage(...)
validate_rendering(...)
build_draft_coverage(...)
```

CLI 只负责参数与展示。

---

# 16. 错误模型

复用现有结构，增加等价错误：

```text
GENERATOR_SPEC_NOT_FOUND
GENERATOR_SPEC_CONFLICT
GENERATOR_INPUT_INVALID
GENERATOR_IDENTITY_MISMATCH
GENERATOR_SKELETON_EXECUTION_FAILED
GENERATOR_SKELETON_INVALID
GENERATOR_RENDERING_EXECUTION_FAILED
GENERATOR_RENDERING_INVALID
GENERATOR_NODE_COVERAGE_INCOMPLETE
GENERATOR_BUDGET_VIOLATION
GENERATOR_B_NODE_EXPANDED
GENERATOR_C_NODE_RETURNED
GENERATOR_UNAUTHORIZED_A_ENHANCEMENT
GENERATOR_AVERAGE_WEIGHTING
GENERATOR_FORBIDDEN_REVEAL
GENERATOR_UNAUTHORIZED_SETTING
GENERATOR_PERSISTENT_WRITE
WORKSPACE_VIOLATION
STOP_BEFORE_AUDIT
```

错误包含 stage、retryable、task ID 和安全 source IDs。

---

# 17. 必须落地的 active Specs

至少建立：

- `generator-global`
- `generator-skeleton`
- `generator-rendering`
- `generator-dialogue`
- `generator-action`
- `generator-emotion`
- `generator-exposition`

每个模块：

- versioned。
- active。
- 可独立检索。
- 有 required inputs。
- 有 completion checks。
- 有 prohibited actions。
- 不包含生产正文。

---

# 18. 索引与 Retrieval

Generator Specs 属于 shared system knowledge，进入：

```text
index/shared.db
```

要求：

- `document_type=generator_spec` 精确过滤。
- 按 scope/task_type/scene_type/status/version 过滤。
- story override 进入对应隔离范围。
- drafts 与 runtime 不进入索引。
- deprecated 默认不召回。
- module selection 优先 metadata。

复用现有 retrieval runner。

至少测试：

- global mandatory 可召回。
- task/scene exact match。
- deprecated 排除。
- story override 隔离。
- runtime draft 不可通过 Spec 查询召回。

---

# 19. 自动化测试

可新增等价文件：

```text
tests/test_generator_spec_schema.py
tests/test_generator_spec_selection.py
tests/test_generator_input.py
tests/test_generator_skeleton_validation.py
tests/test_generator_rendering_validation.py
tests/test_generator_runtime.py
```

必须覆盖：

## Spec

- metadata 合法/非法。
- active/deprecated。
- supersedes。
- mandatory conflict。
- task/scene selector。
- story/timeline isolation。
- 一次性内容误入 Spec 被拒绝。

## Input

- 缺 execution_contract。
- 缺 generation_plan。
- identity mismatch。
- invalid planning status。
- raw Outline 旁路输入。
- deprecated module。
- provenance 完整。

## Skeleton

- 所有 plan nodes 有 disposition。
- C 不出现。
- B 压缩。
- merged 保持合并。
- must_happen 完整。
- forbidden reveal 未出现。
- 无新增重大关系变化。
- 非平均长度。
- coverage 缺失失败。

## Rendering

- 只强化 S 与授权 A。
- 未授权 A 强化失败。
- B 膨胀失败。
- C 回流失败。
- 节点顺序不变。
- 不新增象征、回忆、关系变化。
- style 不改变事实。
- rendered coverage 可追踪 skeleton。

## Runtime

- skeleton 失败不运行 rendering。
- 原子写。
- dry inspect 无写入。
- runtime 不索引。
- production manifest 不变。
- STOP_BEFORE_AUDIT。

---

# 20. 测试夹具

使用非 production fixture，包含 10 个“战后修正期”节点：

- n1 回到迦勒底并报告：B/compress
- n2 奥尔加玛丽总结交手：B/merge
- n3 研究悖论引擎：A/normal
- n4 收到卡莲来信：A/normal
- n5 神琦灰下战书：A/normal
- n6 追问灵子转移：B/compress
- n7 解释故尊复现和技术锁死：A/controlled_information_release
- n8 立香与士郎互诉心意并确定关系：S/expand
- n9 召唤千子村正：B/merge
- n10 村正调侃并准备出发：B/compress

验证：

- 两阶段协议。
- 节点覆盖。
- 非平均分配。
- B/C/S/A 权限。
- 信息释放。
- 关系核心。

不得写入 production Outline/History。

---

# 21. 结构验收与真实验收分离

结构化 fake 可以证明：

- Spec 选择正确。
- input 正确。
- 两阶段顺序正确。
- validators 正确。
- runtime 正确。
- 错误停止正确。
- 正式资料不变。

只有真实 executor 可证明：

- 骨架因果有效。
- 关系核心展开合理。
- 信息释放合理。
- 渲染文风受控。
- B 级过渡自然压缩。
- 正文不是机械模板。

真实 executor 不可用时不能声称全部完成。

---

# 22. 文档更新

更新：

```text
novel-rag/ARCHITECTURE.md
novel-rag/WORKFLOW.md
```

记录：

- Generator 职责。
- Spec 目录与模块。
- generator_input。
- 两阶段生成。
- coverage/budget。
- runtime。
- fake/real。
- CLI。
- STOP_BEFORE_AUDIT。
- 正式资料零修改。

Skills 只最小同步。

---

# 23. 实施顺序

1. 基线与 Planning 门禁。
2. Schema、目录与模板。
3. 模块选择与 shared index。
4. generator_input builder/validator。
5. skeleton Spec、coverage 与 validator。
6. rendering Spec、授权与 validator。
7. runtime 与 CLI。
8. retrieval/isolation/error tests。
9. production manifest compare。
10. real run（若 executor 可用）。
11. 文档。

---

# 24. 最终验收场景

1. Global Specs 可检索。
2. Deprecated 不生效。
3. Story override 不串库。
4. 缺 execution_contract 拒绝。
5. 缺 generation_plan 拒绝。
6. Skeleton 覆盖全部节点。
7. B 保持压缩。
8. C 不回流。
9. S 可展开。
10. 未授权 A 不强化。
11. merged 不拆开。
12. rendering 不改顺序。
13. 不新增重大设定。
14. 不新增关系变化。
15. forbidden reveal 不出现。
16. 平均用力可检测。
17. runtime 不索引。
18. skeleton 失败不运行 rendering。
19. 完成后 STOP_BEFORE_AUDIT。
20. production manifest 不变。
21. fake/real 分开报告。

---

# 25. 完成定义

- [ ] shared generator 目录。
- [ ] Generator Spec schema。
- [ ] active/deprecated/version。
- [ ] 7 个基础 active Specs。
- [ ] shared index 可检索。
- [ ] module selector。
- [ ] generator_input builder/validator。
- [ ] 两阶段强制顺序。
- [ ] skeleton/rendered output contract。
- [ ] node coverage。
- [ ] budget validation。
- [ ] B/C/S/A 检查。
- [ ] 四类表现协议。
- [ ] runtime 原子写。
- [ ] CLI。
- [ ] retrieval/isolation tests。
- [ ] production manifest 不变。
- [ ] STOP_BEFORE_AUDIT。
- [ ] 文档。
- [ ] fake/real 状态诚实报告。

---

# 26. 最终回复格式

```markdown
## 完成状态
- Generator Spec Foundation：
- Static validation：
- Fake integration：
- Real Generator Executor：

## 修改文件
- path：作用

## Active Generator Specs
- generator_id / version / scope

## 实际 CLI
```text
真实命令
```

## 测试结果
- 命令：
- 结果：

## Runtime 验收
- skeleton：
- rendering：
- coverage：
- STOP_BEFORE_AUDIT：

## 正式资料保护
- manifest before：
- manifest after：
- result：

## 未解决问题
- 无 / 明确列出
```

不得把 Spec + fake 测试通过描述成真实小说生成语义验收通过。
