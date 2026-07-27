---
name: codex-goal-generator-draft-coverage-contract-closure
description: 闭合真实 Generator Skeleton 输出与 draft_coverage validator 之间的协议；安全生成或修复 coverage，不改写骨架正文，并继续真实 Rendering 与 Audit。
mode: goal
workspace: D:\Novel
---

# Goal：Generator Draft Coverage Contract Closure

当前真实 E2E 已推进到：

```text
Outline                 PASS
Real Ruler              PASS
Real Judgment           PASS
generation_plan         VALIDATED
Real Generator Skeleton 已执行
draft_coverage.nodes    INVALID / MISSING
Rendering               NOT RUN
Audit                   NOT RUN
```

本任务只解决 Generator 输出合同问题：

```text
validated generation_plan
→ real Generator Skeleton
→ raw skeleton output
→ draft_coverage parse / canonicalize
→ strict coverage validation
→ 最多一次 coverage-only repair
→ validated skeleton + coverage
→ real Rendering
→ rendering coverage validation
→ real Audit
→ STOP_BEFORE_REVISION
```

不得重新修改 Judgment，不得用 adapter 猜测节点映射，不得让 coverage repair 改写骨架正文。

---

# 1. 当前失败性质

真实 Generator 已经生成 Skeleton，但没有提供 validator 所要求的合法：

```yaml
draft_coverage:
  nodes:
    -
```

因此正确门禁行为是：

```text
Skeleton draft 存在
+ coverage 不合法
→ Skeleton stage 未完成
→ Rendering 不得启动
→ Audit 不得启动
```

这不是 Generator 语义一定失败，而是：

```text
Generator draft output contract 未闭合
```

本任务必须区分：

1. Skeleton 正文本身。
2. Skeleton 的节点 coverage 元数据。
3. coverage validator。
4. 后续 Rendering 输入门禁。

---

# 2. 唯一目标

建立一个可靠的 Generator output boundary：

```text
raw Generator response
→ lossless preservation
→ parse draft text
→ parse coverage
→ safe canonicalization
→ strict coverage validation
→ optional one-shot coverage repair
→ invariant validation
→ validated skeleton artifact
```

只有满足以下条件才能进入 Rendering：

```text
skeleton text valid
AND
draft_coverage valid
AND
all required generation_plan nodes accounted for
AND
no forbidden C node returned
AND
no semantic drift
```

---

# 3. 硬边界

## 3.1 工作区

所有写入仅限：

```text
D:\Novel
```

复用现有 workspace guard。

## 3.2 生产资料零修改

测试前后以下内容必须字节级不变：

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

不得：

- 把 Skeleton 或 Rendering 写入正式 History。
- 更新 State。
- 标记 Outline 完成。
- 把 runtime draft 或 coverage 加入索引。
- 自动执行 Revision。
- 修改生产 CLI 的故事接入。

## 3.3 本次允许修改

只允许最小修改真实等价位置：

```text
novel_rag/generator.py
novel_rag/codex_executor.py
novel_rag/<draft coverage schema/validator/parser>
novel_rag/<runtime writer>
novel_rag/<structured errors>

scripts/run_codex_self_e2e.py
tests/
novel-rag/shared/generator/
novel-rag/shared/templates/
novel-rag/ARCHITECTURE.md
novel-rag/WORKFLOW.md
```

只有确有必要时才升级 active Generator Spec。

若升级：

- 新建版本。
- 原版本 deprecated。
- 更新 manifest/version-map/module-defaults。
- 禁止无痕覆盖。

## 3.4 本次禁止修改

不得修改：

- Outline。
- Ruler。
- Judgment 语义与 schema。
- generation_plan。
- S/A/B/C 判定。
- Audit Spec。
- Revision/Reviser。
- Canon Writeback。
- 生产故事资料。
- E2E 的核心验收条件。

---

# 4. 开始前必须读取

读取：

```text
D:\Novel\AGENTS.md                                      # 若存在
D:\Novel\novel-rag\ARCHITECTURE.md
D:\Novel\novel-rag\WORKFLOW.md
D:\Novel\skills\workflow.md
D:\Novel\skills\add_rag.md
D:\Novel\skills\update.md
```

定位真实实现：

```text
Generator input builder
Generator skeleton prompt builder
Generator rendering prompt builder
CodexStageExecutor
skeleton response parser
draft envelope parser
draft coverage schema
draft coverage validator
budget validator
B/C/S/A authorization validator
runtime transaction writer
E2E resume mechanism
structured errors
```

读取 active Generator Specs：

```text
novel-rag/shared/generator/active/**
novel-rag/shared/style-audit/active/**
novel-rag/shared/registry/module-defaults.yaml
novel-rag/shared/registry/version-map.yaml
```

读取当前失败 run 中的：

```text
validated generation-plan.yaml
generator-input.yaml
real Skeleton raw response
skeleton-draft.md
skeleton-validation.yaml
draft-coverage*.yaml
Codex stage logs
```

以实际最新 run ID 为准，不要假设路径名称。

不得只根据最终报告推断模型输出。

---

# 5. Contract Facts

编码前形成：

```yaml
generator_coverage_contract_facts:
  schema_location:
  validator_location:
  parser_location:
  prompt_location:
  contract_version:

  root_shape:
  nodes_shape:
  required_root_fields:
  required_node_fields:

  status_enum:
  importance_enum:
  treatment_enum:
  coverage_disposition_enum:

  span_representation:
  span_base: line | paragraph | character | section
  span_indexing: zero_based | one_based
  merge_rules:
  compression_rules:
  c_node_rules:
  authorization_rules:
```

以真实代码 validator 为唯一真相源。

必须明确：

- `draft_coverage.nodes` 的真实字段。
- 节点 ID 来自 generation_plan 的哪个字段。
- merged node 如何表示。
- compressed node 如何表示。
- omitted/forbidden node 是否应有 span。
- 一个 plan node 是否允许多个 spans。
- 一个 span 是否允许覆盖多个 merged nodes。
- Skeleton 和 Rendering 是否共用 schema。
- `actual_size` 如何计算。
- span 是行号、段落 ID 还是字符范围。

禁止在未读 schema 时自行发明字段。

---

# 6. 推荐输出架构

优先采用单次 Generator 调用返回结构化 envelope：

```yaml
generator_stage_output:
  draft:
    format: markdown
    content: |
      ...

  draft_coverage:
    task_id:
    stage: skeleton
    nodes:
      - plan_node_id:
        outline_node_ids:
          -
        importance:
        treatment:
        status:
        output_spans:
          -
        actual_size:
        deviations:
          -
        source_trace:
          -
```

如果当前 transport 对“大段 Markdown + JSON 对象”不稳定，允许使用等价双 artifact 协议：

```text
模型结构化响应
├── draft_text
└── draft_coverage
```

然后 runtime writer 分别写：

```text
skeleton-draft.md
draft-coverage-skeleton.yaml
```

不推荐继续让模型只输出裸 Markdown，再期待 parser 从正文中猜 coverage。

---

# 7. Raw Preservation

每次真实 Generator 调用先保存：

```text
runtime/<task_id>/generator/
├── raw-skeleton-response-attempt-01.json
├── parsed-skeleton-output-attempt-01.yaml
├── skeleton-draft-attempt-01.md
├── coverage-attempt-01.yaml
├── coverage-canonicalization-attempt-01.yaml
└── coverage-validation-attempt-01.yaml
```

若触发 repair：

```text
├── coverage-repair-request-attempt-02.yaml
├── raw-coverage-repair-attempt-02.json
├── coverage-attempt-02.yaml
├── coverage-canonicalization-attempt-02.yaml
└── coverage-validation-attempt-02.yaml
```

最终：

```text
├── skeleton-draft.md
├── draft-coverage-skeleton.yaml
└── skeleton-validation.yaml
```

要求：

- attempt 01 永不覆盖。
- repair 不能覆盖原 Skeleton。
- final skeleton 必须与 attempt 01 正文 hash 一致。
- 不保存隐藏链式推理或凭证。

---

# 8. Safe Coverage Canonicalization

实现独立、幂等 canonicalizer。

建议职责：

```python
canonicalize_draft_coverage(
    raw_coverage,
    *,
    generation_plan,
    draft_text,
    stage,
) -> CanonicalizationResult
```

## 8.1 允许转换

只允许无语义歧义的结构转换：

- `coverage` 历史根名 → canonical `draft_coverage`。
- `items` 历史别名 → canonical `nodes`。
- 单个 span object → 单元素 span list。
- 明确的字段别名映射。
- count 字段根据 nodes 计算。
- stage/task identity 从已验证 runtime 注入。
- 按 schema 允许的空 list 归一。

所有别名：

- 集中定义。
- 版本化。
- 有测试。
- 禁止模糊匹配。

## 8.2 禁止转换

不得自动：

- 根据正文猜 plan node。
- 根据关键词决定 node span。
- 给缺失 node 造 coverage。
- 把全部正文映射到每个 node。
- 将未知 node ID 改成最相似 ID。
- 删除重复 ID。
- 改 importance/treatment。
- 改 merged/compressed 关系。
- 给 C node 补入正文 span。
- 将 coverage failure 降级为 warning。
- 改写 Skeleton 正文。
- 通过修改 generation_plan 迎合 coverage。

## 8.3 幂等

必须满足：

```text
canonicalize(canonicalize(x)) == canonicalize(x)
```

---

# 9. Coverage Validator

继续使用正式 validator，不建立宽松旁路。

至少验证：

## 9.1 Identity

- task_id。
- story_id/timeline_id。
- stage=skeleton。
- generation_plan ID/version。
- draft hash。

## 9.2 完整性

- generation_plan 中每个 required node 都有 coverage disposition。
- node ID 唯一。
- 不存在未知 node。
- 不存在静默缺失。
- merge/compress 规则合法。
- C node 不得在正文回流。

## 9.3 Span

- span 可解析。
- span 在 draft 边界内。
- start <= end。
- span 指向真实非空文本。
- span index 规则一致。
- merged nodes 可合法共用 span。
- omitted/forbidden node 不应伪造正文 span。
- actual_size 与 span 可核验。

## 9.4 计划一致性

- importance 与 generation_plan 一致。
- treatment 与 generation_plan 一致。
- authorization 未改变。
- node 顺序没有被 coverage 重排。
- S node 可见。
- B/compressed node 没有异常膨胀。
- forbidden C node 不出现。
- required effect 可定位。

## 9.5 Draft Hash

coverage 必须记录或绑定：

```text
draft_hash
```

任何正文变化都使 coverage 失效。

---

# 10. Coverage-only Repair

第一次 canonicalization + validation 仍失败时，允许一次真实 repair。

Repair 不是重新生成 Skeleton。

## 10.1 Repair 输入

```yaml
coverage_repair_input:
  stage: generator_skeleton_coverage_repair
  immutable_draft:
    hash:
    content:
  generation_plan:
  original_coverage:
  canonicalized_coverage:
  validation_errors:
  authoritative_coverage_contract:
  constraints:
    -
```

## 10.2 Repair 指令

必须明确：

```text
只返回 draft_coverage。
不得返回新正文。
不得修改、重写、补充或删减 Skeleton。
不得重新做 Judgment。
不得改变 plan node 的 importance、treatment、merge 或 compression。
只能把现有正文 span 映射到 generation_plan nodes。
```

## 10.3 Repair 能做什么

- 补全缺失的 coverage nodes。
- 将 node 映射到现有 draft spans。
- 修正非法字段结构。
- 修正 span 边界。
- 修正与 generation_plan 不一致的元数据。
- 为 merged nodes 指向共同 span。
- 为 compressed nodes 标注短 span。

## 10.4 Repair 不能做什么

- 新增正文来覆盖缺失节点。
- 把未写出的节点标记为 covered。
- 把所有节点映射到整篇。
- 删除 generation_plan node。
- 改变 draft。
- 改变 node priority。
- 把 C node 合法化。
- 发明新的 story facts。

如果某 required node 实际没有写进 Skeleton，repair 必须返回：

```text
coverage_status: missing_in_draft
```

然后 validator 失败：

```text
GENERATOR_NODE_COVERAGE_INCOMPLETE
```

这类情况需要重新生成 Skeleton，不属于 coverage-only repair 可解决范围。

## 10.5 最大次数

最多一次 coverage repair。

仍失败：

```text
GENERATOR_COVERAGE_REPAIR_FAILED
STOP_BEFORE_RENDERING
```

不得无限重试。

---

# 11. Skeleton Semantic Invariants

Repair 前后验证：

```yaml
skeleton_invariants:
  draft_hash_changed:
  generation_plan_changed:
  node_order_changed:
  importance_changed:
  treatment_changed:
  merge_mapping_changed:
  compression_mapping_changed:
  node7_information_release_changed:
  node8_priority_changed:
  forbidden_reveals_changed:
```

全部必须为：

```text
false
```

coverage repair 只允许变化 coverage artifact。

---

# 12. Prompt Contract Hardening

强化真实 Skeleton prompt。

必须提供：

- 完整 canonical coverage schema。
- 当前真实字段名。
- span 表示法。
- 合法 status enum。
- generation_plan node ID 清单。
- merged/compressed 映射要求。
- C node 行为。
- draft 与 coverage 同时输出要求。
- 输出前自检清单。
- “不得自造字段或 enum”。
- “不得遗漏 draft_coverage.nodes”。

Prompt 中的 enum 和 required fields 必须由代码从 authoritative schema 生成，避免漂移。

不要复制第二份手写 schema。

---

# 13. Rendering 输入门禁

Rendering 启动前必须确认：

```yaml
rendering_gate:
  skeleton_draft_valid: true
  skeleton_coverage_valid: true
  draft_hash_match: true
  generation_plan_valid: true
  unresolved_coverage_errors: 0
```

不满足任一项：

```text
STOP_BEFORE_RENDERING
```

不得让 Rendering “顺便修 Skeleton coverage”。

---

# 14. Rendering Coverage

真实 Rendering 也必须输出合法 coverage。

原则：

- rendered coverage 继承 skeleton coverage 的 node identity。
- 可更新 spans 和 actual_size。
- 不得改变 importance/treatment。
- 不得让 B/C 节点在渲染中膨胀或回流。
- merged nodes 保持。
- node 7 信息释放不扩大。
- node 8 授权保持。

可以复用同一 coverage canonicalizer/validator，stage 参数为：

```text
rendering
```

如果 Rendering coverage 失败，允许同样一次 coverage-only repair，但：

- 不修改 rendered draft。
- 不执行第二次 rendering。
- 最多一次。
- 失败则 Audit 不运行。

---

# 15. Static Coverage 与 Semantic Coverage

区分：

```yaml
coverage_check_mode:
  structural:
  semantic:
```

结构检查可确定：

- ID。
- span。
- count。
- enum。
- hash。
- budget。
- merge mapping。

语义检查判断：

- span 是否真正实现 required effect。
- S node 是否得到足够展开。
- B node 是否只承担过渡。
- node 7 是否控制信息。
- node 8 是否完整形成关系过程。

不得用简单关键词匹配冒充完整语义 coverage。

真实语义判断可以由 Generator validation stage 或后续 Audit 完成，但结构 coverage 必须在 Rendering 前通过。

---

# 16. 错误模型

增加或复用等价错误：

```text
GENERATOR_COVERAGE_MISSING
GENERATOR_COVERAGE_PARSE_FAILED
GENERATOR_COVERAGE_CANONICALIZATION_FAILED
GENERATOR_COVERAGE_NODES_MISSING
GENERATOR_COVERAGE_DUPLICATE_NODE
GENERATOR_COVERAGE_UNKNOWN_NODE
GENERATOR_COVERAGE_REQUIRED_NODE_MISSING
GENERATOR_COVERAGE_INVALID_SPAN
GENERATOR_COVERAGE_DRAFT_HASH_MISMATCH
GENERATOR_COVERAGE_PLAN_MISMATCH
GENERATOR_COVERAGE_C_NODE_RETURNED
GENERATOR_COVERAGE_B_NODE_EXPANDED
GENERATOR_COVERAGE_REPAIR_REQUIRED
GENERATOR_COVERAGE_REPAIR_FAILED
GENERATOR_COVERAGE_SEMANTIC_DRIFT
STOP_BEFORE_RENDERING
```

错误必须包含 task_id、stage、attempt、path、retryable、plan node IDs 和安全 source IDs。

---

# 17. 测试

可新增：

```text
tests/test_generator_coverage_canonicalization.py
tests/test_generator_coverage_validation.py
tests/test_generator_coverage_repair.py
tests/test_generator_contract_consistency.py
tests/test_generator_real_response_regression.py
```

## 17.1 Canonicalization

覆盖：

1. canonical coverage no-op。
2. `items → nodes`。
3. 单 span → list。
4. task/stage identity 注入。
5. unknown field 不静默删除。
6. missing nodes 不自动补。
7. duplicate node。
8. unknown node。
9. importance 不变。
10. treatment 不变。
11. 幂等。

## 17.2 Span Validation

覆盖：

1. 合法 span。
2. 越界。
3. 空 span。
4. start > end。
5. draft hash mismatch。
6. merged nodes 共用 span。
7. omitted node 错误带 span。
8. covered node 无 span。
9. actual_size 不一致。

## 17.3 Repair

覆盖：

1. 缺 nodes 触发一次 repair。
2. repair 只返回 coverage。
3. repair 改正文 hash 被拒绝。
4. repair 改 importance 被拒绝。
5. repair 改 treatment 被拒绝。
6. repair 改 merge mapping 被拒绝。
7. repair 将整篇映射全部 nodes 被拒绝或警告。
8. required node 实际缺失时不得伪造 covered。
9. repair 成功后 Rendering gate 开启。
10. repair 失败时 Rendering/Audit 不运行。
11. 最多一次 repair。

## 17.4 Contract Consistency

验证：

```text
prompt coverage fields == validator fields
Generator Spec contract == validator contract
Skeleton/Rendering stage enum == validator enum
```

## 17.5 真实失败响应回归

从最新失败 run 的真实 Skeleton raw response 制作脱敏 fixture。

要求：

- 保留 `draft_coverage.nodes` 缺失问题。
- 不保留凭证或隐私路径。
- fixture 不得按文件名特殊处理。
- 应证明 canonicalization 不会凭空制造 coverage。
- 应触发一次 coverage-only repair。

## 17.6 全量回归

继续通过：

- Outline Foundation。
- Planning Foundation。
- Judgment closure tests。
- Generator 21 scenarios。
- Audit 23 scenarios。
- full unit。
- retrieval。
- isolation。
- workspace。
- runtime not indexed。

---

# 18. E2E Resume

使用新的 run ID，例如：

```text
20260727-real-04
```

如占用则生成唯一 ID。

优先从最新成功的：

```text
validated generation_plan
generator_input
selected Generator Specs
selected Style Audit
```

继续。

记录：

```yaml
resumed_from:
  run_id:
  validated_artifacts:
    -
  hashes:
    -
```

不得复用旧的非法 coverage 作为最终产物。

顺序：

```text
Real Skeleton attempt 01
→ coverage canonicalization
→ validation
→ optional coverage repair
→ Rendering
→ rendering coverage validation/repair
→ Audit
→ STOP_BEFORE_REVISION
```

---

# 19. 真实验收

## 19.1 Skeleton

通过条件：

- Skeleton draft 合法。
- coverage nodes 完整。
- 十个 plan nodes 均有合法 disposition。
- B/merge/compress 保持。
- C 不回流。
- node 7 映射到受控信息段。
- node 8 映射到核心关系段。
- draft hash 匹配。
- 不出现 marker。
- 无重大新增设定。

## 19.2 Rendering

通过条件：

- 基于已验证 Skeleton。
- coverage 合法。
- 节点顺序与事实不变。
- S/A 授权不变。
- B 不膨胀。
- C 不回流。
- node 7 未过度揭示。
- node 8 仍为核心。
- draft hash/coverage 绑定正确。

## 19.3 Audit

真实运行：

```text
Audit
→ audit-report.yaml
→ revision-plan.yaml
→ STOP_BEFORE_REVISION
```

Audit 可以发现内容问题。

若 report/revision 合法并正确阻止 release，可记：

```text
PASS_WITH_CONTENT_ISSUES
```

不得执行 Reviser。

---

# 20. 状态枚举

最终总体状态：

```text
PASS
PASS_WITH_COVERAGE_REPAIR
PASS_WITH_CONTENT_ISSUES
REAL_SKELETON_FAIL
REAL_SKELETON_COVERAGE_FAIL
REAL_RENDERING_FAIL
REAL_RENDERING_COVERAGE_FAIL
REAL_AUDIT_FAIL
PRODUCTION_WRITE_VIOLATION
```

说明：

- `PASS_WITH_COVERAGE_REPAIR`：正文未改，coverage-only repair 一次成功。
- coverage repair 改正文或计划，不算成功。
- Skeleton 实际缺节点时应是 Skeleton semantic fail，不得伪装成 coverage fail。

---

# 21. 实现修复轮次

最多允许：

```text
2 轮代码修复
```

每轮：

```text
代码修改
→ 相关单测
→ 全量 Foundation 回归
→ 新 runtime E2E
```

不得无限重试烧额度。

真实 Generator coverage-only repair：

```text
每个阶段最多 1 次
```

Skeleton 与 Rendering 分别计数。

---

# 22. Production CLI 保持独立

本任务不处理：

- production active Outline 导入。
- real executor 接入 production CLI。
- 正式故事写入。
- verify_planning_pipeline 第 15 项。

最终报告中仍单独说明 production 状态。

---

# 23. 文档

更新：

```text
novel-rag/ARCHITECTURE.md
novel-rag/WORKFLOW.md
```

记录：

- Generator structured output。
- draft/coverage 分离。
- raw preservation。
- coverage canonicalization。
- coverage-only repair。
- draft hash binding。
- Rendering gate。
- Skeleton/Rendering coverage。
- static/semantic 区分。
- E2E resume。
- STOP_BEFORE_RENDERING / STOP_BEFORE_REVISION。

---

# 24. 完成定义

- [ ] 读取真实 coverage schema/validator/prompt。
- [ ] Contract Facts。
- [ ] raw Skeleton response 无损保存。
- [ ] draft 与 coverage 分离。
- [ ] canonicalizer。
- [ ] canonicalizer 幂等。
- [ ] 不自动猜 node mapping。
- [ ] 正式 coverage validator 是唯一 gate。
- [ ] node count/ID/span/hash 检查。
- [ ] generation_plan 一致性检查。
- [ ] coverage-only repair。
- [ ] repair 不修改 draft。
- [ ] repair 不修改 plan。
- [ ] repair 最多一次。
- [ ] invariant diff。
- [ ] prompt/schema/spec 一致性。
- [ ] 真实失败响应回归 fixture。
- [ ] 全量 Foundation 回归。
- [ ] 新 run ID。
- [ ] 真实 Skeleton coverage validated。
- [ ] 真实 Rendering 运行并 validated。
- [ ] 真实 Audit 运行。
- [ ] audit-report/revision-plan 合法。
- [ ] STOP_BEFORE_REVISION。
- [ ] runtime 不索引。
- [ ] production manifest NO CHANGES。
- [ ] production CLI 问题未混入。

---

# 25. 最终报告格式

```markdown
# Generator Draft Coverage Contract Closure

## 总体结果
- status:
- run_id:
- resumed_from:
- executor:

## Contract Facts
- schema:
- validator:
- prompt:
- active Generator Spec:
- contract version:
- span representation:

## 实现
- structured output:
- raw preservation:
- canonicalizer:
- coverage-only repair:
- draft hash binding:
- rendering gate:
- prompt hardening:

## 原失败回归
- source fixture:
- missing nodes behavior:
- repair behavior:
- result:

## Real Skeleton
- attempt count:
- draft:
- coverage:
- repair:
- node count:
- node 7:
- node 8:
- B/C:
- invariant diff:

## Real Rendering
- draft:
- coverage:
- repair:
- validation:

## Real Audit
- result:
- highest severity:
- release_allowed:
- revision plan:
- STOP_BEFORE_REVISION:

## 测试
- unit:
- Foundation:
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

不得把 coverage-only repair 写成“重新生成 Skeleton”。

不得把 adapter 伪造的 coverage 报告成模型真实 coverage。

不得因为 Coverage 通过就声称正文语义一定正确；内容质量仍由真实 Audit 判断。
