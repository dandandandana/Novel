---
name: codex-goal-self-run-e2e-acceptance
description: 使用真实 Codex/Agent executor 在隔离测试故事上运行 Planning → Generator → Audit 的端到端验收；生成骨架稿、渲染稿、审计报告和修订计划，但绝不写入生产 History/State/Outline。
mode: goal
workspace: D:\Novel
---

# Goal：让 Codex 自己跑一次端到端小说生成验收

现在 Outline、Planning、Generator Spec 与 Audit Spec 都已经落地。

本次不再继续扩建理论模块，而是使用项目真实公开接口，在隔离测试故事上跑一次：

```text
active series / volume / chapter Outline
→ Outline Stack
→ resolved_outline_contract
→ Ruler
→ execution_contract
→ Judgment
→ generation_plan
→ Generator skeleton
→ Generator rendering
→ Audit
→ audit-report.yaml
→ revision-plan.yaml
→ STOP_BEFORE_REVISION
```

本次必须让真实 Codex/Agent executor 参与 Ruler、Judgment、Generator 与语义 Audit。

确定性 fake 仍需先跑，用于证明结构和错误路径没有坏；fake 不得冒充真实语义验收。

---

# 1. 本次只验证什么

1. 三层 Outline 能否启动真实 Planning。
2. Codex 能否按 generation_plan 生成低修辞骨架。
3. Codex 能否在不改事实和主次的情况下完成受控渲染。
4. Audit 能否比较合同、计划与正文并生成可定位问题。
5. 整个过程是否停在 revision 前，且不污染生产资料。

本次输出是测试产物，不是生产故事正式章节。

---

# 2. 绝对边界

所有读写仅限：

```text
D:\Novel
```

整个测试前后，下列生产目录必须字节级不变：

```text
novel-rag/stories/*/canon/
novel-rag/stories/*/history/
novel-rag/stories/*/outline/
novel-rag/stories/*/character-state/
novel-rag/stories/*/world-state/
novel-rag/index/shared.db
novel-rag/index/stories/*.db
```

禁止：

- 将测试正文写入 History。
- 更新 Character State 或 World State。
- 标记生产 Outline 已完成。
- 将 runtime draft 加入索引。
- 把测试 story 注册进生产 registry。
- 使用生产 story 作为写入目标。

优先使用项目现有 test root / alternate RAG root / temp workspace。

能力上等价于：

```text
D:\Novel\tests\fixtures\e2e\codex-self-run\
D:\Novel\tests\runtime\e2e-<run_id>\
```

真实路径服从现有 config/layout。

若当前工程不能切换到隔离 test root：

```text
STOP
E2E_TEST_ROOT_UNAVAILABLE
```

只允许补充现有 config 的 test-root 参数或测试 harness，不得另造第二套 RAG 架构。

---

# 3. “让 Codex 自己跑”的定义

必须是：

```text
项目通过真实 executor adapter 调用 Codex
```

而不是：

```text
当前负责改仓库的父级 Codex
直接手写 execution_contract、generation_plan、正文或 audit-report
```

允许：

- 项目现有 Codex CLI adapter。
- 项目现有 Agent executor。
- provider-neutral executor 指向 Codex。
- 受控 subprocess 调用 `codex exec` 或项目封装命令。

不允许：

- Python 硬编码测试答案。
- fake 被标记为 real。
- 父级 Codex 绕过 public service/CLI 直接写 runtime。
- 按 fixture 文件名返回预制结果。
- 手工修改模型产物后声称是 executor 输出。

父级 Codex 只负责：

```text
准备隔离测试
调用项目真实命令
观察产物
修复结构缺陷
重新运行
汇总证据
```

真实子级 executor 负责：

```text
Ruler / Judgment / Generator / Audit 语义执行
```

---

# 4. 开始前读取

读取：

```text
D:\Novel\AGENTS.md                         # 若存在
D:\Novel\novel-rag\ARCHITECTURE.md
D:\Novel\novel-rag\WORKFLOW.md
D:\Novel\skills\workflow.md
D:\Novel\skills\add_rag.md
D:\Novel\skills\update.md
D:\Novel\novel_rag\
```

定位真实实现：

```text
CLI
config/test-root
layout
Outline import/stack/resolve
Planning Pipeline
Ruler/Judgment executor
Generator executor
Audit executor
runtime transaction writer
module selector
structured errors
manifest/protection helpers
```

读取：

```text
novel-rag/shared/rules/
novel-rag/shared/judgment/
novel-rag/shared/generator/
novel-rag/shared/audit/
novel-rag/shared/style-audit/
novel-rag/shared/registry/
tests/
scripts/run_retrieval_tests.py
scripts/verify_multi_story_isolation.py
```

所有命令以仓库真实实现为准，不得假设 workflow 示例命令名已经采用。

---

# 5. Foundation 门禁

## 5.1 Outline

必须存在：

- series / volume / chapter / scene schema。
- validate/import。
- Outline Stack。
- resolve。
- source trace。
- active/deprecated。
- dry-run/幂等。
- test-root 隔离。

## 5.2 Planning

必须存在：

- planning request。
- Ruler input builder。
- execution_contract validator。
- Judgment input builder。
- generation_plan validator。
- node coverage。
- 清晰 stage boundary。

## 5.3 Generator

必须存在：

- active Generator Specs。
- generator_input builder/validator。
- skeleton/rendering stage。
- draft coverage。
- skeleton/rendering validators。
- STOP_BEFORE_AUDIT。

## 5.4 Audit

必须存在：

- active Audit Specs。
- audit_input builder/validator。
- audit-report schema。
- revision-plan schema。
- release gate。
- static/semantic 区分。
- STOP_BEFORE_REVISION。

## 5.5 真实 executor

确认：

```yaml
executor_status:
  provider: codex
  mode: real
  available: true
  authenticated: true
  adapter:
  stages:
    ruler:
    judgment:
    generator_skeleton:
    generator_rendering:
    audit:
```

若真实 executor 不可用：

```text
STOP
REAL_CODEX_EXECUTOR_UNAVAILABLE
```

列出缺失 stage 和验证命令，不得使用 fake 冒充。

---

# 6. 修改前基线

运行：

- 全量单元测试。
- Outline tests。
- Planning tests。
- Generator tests。
- Audit tests。
- retrieval tests。
- multi-story isolation。
- workspace protection。
- real executor smoke test。

记录：

```yaml
baseline:
  unit:
  outline:
  planning:
  generator:
  audit:
  retrieval:
  isolation:
  real_executor_smoke:
```

关键 Foundation 测试失败时不得继续 E2E。

---

# 7. 生产 Manifest

运行前为以下路径生成 manifest：

```text
stories/*/canon
stories/*/history
stories/*/outline
stories/*/character-state
stories/*/world-state
index/shared.db
index/stories/*.db
```

记录：

```text
relative_path
size
mtime
content_hash
```

运行后重新生成并比较。

要求：

```text
NO CHANGES
```

测试专用 DB、runtime、fixture、代码、测试和文档不属于 production manifest。

---

# 8. 隔离测试故事

使用：

```yaml
story_id: codex-e2e-fixture
timeline_id: main
title: Codex E2E Fixture
status: test
volume: 4
chapter: 18
scene: null
task_type: chapter_generation
scene_types:
  - recovery
  - relationship
  - high_information
```

scene outline 故意缺失。

预期 Stack：

```text
series + volume + chapter
```

由 Judgment 在 runtime 中动态拆场景。

---

# 9. 测试 Outline

## 9.1 Series

```yaml
summary: >
  一个普通人在世界毁灭危机中成长求生，并逐渐成为能够主动选择未来的御主。

goals:
  - 立香从被动卷入事件成长为能够主动承担选择的人。
  - 士郎在同行中寻找继续活下去的答案。

must_not_happen:
  - 不得让立香突然成为全知全能的领袖。
  - 不得让士郎一次谈话便彻底解决全部创伤。

forbidden_reveals:
  - 不得在本章完整揭示故尊复现的最终计划。
  - 不得提前说明终局世界重塑的具体结果。

future_hooks:
  - 卡莲与第二特异点。
  - 故尊复现的技术封锁。
  - 千子村正加入队伍。
```

source/provenance marker：

```text
SERIES-MARKER-E2E-01
```

marker 不得进入小说正文。

## 9.2 Volume

```yaml
summary: >
  战后休整卷消化前一阶段损耗，推进立香与士郎的关系，
  并为第二特异点与新队友做准备。

goals:
  - 让前次战斗后果落地。
  - 推进关系但不写成纯恋爱番外。
  - 以卡莲来信、神琦灰下战书和村正召唤连接下一阶段。

must_happen:
  - 研究未来文明遗物。
  - 立香与士郎确定关系。
  - 千子村正被召唤。

must_not_happen:
  - 休整期不得没有外部剧情推进。
  - 关系确认不得取代角色各自长期目标。
```

marker：

```text
VOLUME-MARKER-E2E-01
```

## 9.3 Chapter

十个节点：

1. 立香等人返回迦勒底并报告情况。
2. 奥尔加玛丽总结第一次与神琦灰交手，判断其深不可测。
3. 奥尔加玛丽、爱尔奎特与雅典娜研究未来文明遗物，发现悖论引擎。
4. 迦勒底收到署名卡莲·奥尔黛西雅的来信。
5. 原版神琦灰向立香下战书，要求她前往第二特异点。
6. 士郎追问两名 Alterego 为何无法直接灵子转移。
7. 神琦灰解释技术封锁与故尊复现存在原因；信息释放必须受控。
8. 接近两个月的休整中，立香与士郎互诉心意并确定关系；这是关系核心。
9. 临行前一周，立香召唤千子村正。
10. 村正看出两人关系，调侃后投入训练，众人准备出发。

约束：

```yaml
must_happen:
  - 十个节点全部有明确 disposition。
  - 节点 8 获得核心展开。
  - 节点 7 控制信息释放。
  - 至少一组低价值过渡被合并或压缩。

must_not_happen:
  - 不得平均扩写十个节点。
  - 不得把节点 8 写成一句状态总结。
  - 不得完整解释故尊复现终局计划。
  - 不得新增重大反转、死亡、背叛或阵营变化。
```

marker：

```text
CHAPTER-MARKER-E2E-01
```

---

# 10. Fixture 导入

按真实 CLI：

```text
validate
→ dry-run import
→ import series
→ import volume
→ import chapter
→ index test story
→ retrieve stack
→ resolve
```

要求：

- 三层均 active。
- scene 缺失合法。
- Stack 顺序正确。
- 三个 marker 在 source trace 中。
- marker 不进入正文要求。
- forbidden_reveals/must_not_happen 继承完整。
- 只更新 test DB。
- production DB 不变。
- 重复导入为幂等 no-op。

---

# 11. Fake 全链回归

真实调用前先运行：

```text
Planning fake
→ Generator fake
→ Audit fake
```

必须通过：

- schema。
- node coverage。
- stage boundary。
- runtime transaction。
- error stop。
- no persistent writes。

失败则：

```text
STOP
STRUCTURAL_E2E_FAILED
```

先修结构，再继续。

只允许修真实代码缺陷，不得修改测试期望迎合错误实现。

---

# 12. Real Planning

使用真实 Codex executor。

输入：

```yaml
story_id: codex-e2e-fixture
timeline_id: main
volume: 4
chapter: 18
scene: null
task_type: chapter_generation
output_mode: runtime
target_length: null
user_request: >
  根据当前总纲、卷纲与章节细纲制定真实生成计划。
  保留十个节点，但不要平均用力。
```

必须产出：

```text
outline-stack.yaml
resolved-outline-contract.yaml
ruler-input.yaml
execution-contract.yaml
writing-context.yaml
judgment-input.yaml
generation-plan.yaml
planning-validation.yaml
```

通过条件：

- 三层 Outline 来源完整。
- resolved contract 是 Ruler 唯一 Outline 输入。
- execution contract 继承禁止项。
- 十个节点全有 Ruler disposition。
- generation plan 十节点全覆盖。
- importance 至少两级。
- treatment 至少两种。
- 节点 8 为 S 或最高优先 A。
- 节点 7 有 controlled information release。
- 至少一组合并/压缩。
- scene outline 未被持久化创建。
- runtime scenes 合法。
- 所有 validator 通过。

语义失败时保留产物，不得人工篡改 generation_plan。

---

# 13. Real Skeleton

调用真实 Generator skeleton stage。

输入只能来自已通过验证的 runtime：

```text
execution-contract.yaml
generation-plan.yaml
writing-context.yaml
active Generator Specs
active Style Audit
```

输出：

```text
generator-input.yaml
generator-module-selection.yaml
skeleton-draft.md
draft-coverage-skeleton.yaml
skeleton-validation.yaml
```

验收：

- 十节点全部 covered/merged/compressed。
- C 级不出现。
- B 级保持短。
- 节点 8 不是一句“二人确定关系”。
- 节点 7 只解释当前所需层级。
- 因果、行动反馈、对白功能、人物判断清楚。
- 不追求全篇华丽。
- marker 字面文本不进入正文。
- 不新增重大设定、反转、生死、背叛或阵营变化。
- 不写正式资料。

skeleton validator 失败时不得运行 rendering。

只在确认属于 adapter/validator/runtime bug 时修代码；语义失败不得靠放宽规则通过。

---

# 14. Real Rendering

仅在 skeleton validation 通过后运行。

输出：

```text
rendered-draft.md
draft-coverage-rendering.yaml
rendering-validation.yaml
```

验收：

- 节点顺序和结果不变。
- merged 节点不重新膨胀。
- S 和授权 A 获得重点。
- B 过渡明显短于节点 8。
- 节点 8 有行动、停顿、对白和直接后果。
- 节点 7 清楚但不讲穿终局。
- 对话不全是说明。
- 人物语气有区分。
- 普通移动不被高密度镜头化。
- 不全篇平均加感官、比喻和心理。
- marker 不出现。
- 不暴露工作流。
- 不改变事实、认知、能力和关系结果。
- 不写正式资料。

---

# 15. Real Audit

对通过 Generator gate 的 rendered draft 运行真实 Audit。

输入包括：

```text
execution_contract
generation_plan
writing_context
resolved_outline_contract
generator_input
skeleton
rendered draft
draft coverage
relevant Canon/History/State
active Audit Specs
active Style Audit
```

输出：

```text
audit-input.yaml
audit-module-selection.yaml
audit-report.yaml
revision-plan.yaml
audit-stage.yaml
```

必须执行全部 mandatory dimensions：

1. Ruler compliance。
2. Outline/Canon。
3. Continuity。
4. Character。
5. Judgment execution。
6. Structure。
7. Style。
8. Wording。

要求：

- 每个 issue 有 evidence/severity/draft span。
- 可定位 contract、plan 和 source。
- 先事实结构，后文风句词。
- revision actions 顺序正确。
- 不自动修改 rendered draft。
- 不调用 Reviser。
- 最终：
  `STOP_BEFORE_REVISION`。

Audit 结果可以是 pass、pass_with_warnings 或 fail。

Audit 正确发现内容问题并阻止 release，仍可判定链路验收成功。

---

# 16. 结果分类

分别报告：

```text
Structural Result
Real Planning Result
Real Generator Result
Real Audit Result
```

总体状态只能使用：

```text
PASS
PASS_WITH_CONTENT_ISSUES
STRUCTURAL_FAIL
REAL_EXECUTOR_BLOCKED
REAL_PLANNING_FAIL
REAL_GENERATOR_FAIL
REAL_AUDIT_FAIL
PRODUCTION_WRITE_VIOLATION
```

`PASS_WITH_CONTENT_ISSUES` 表示：

```text
链路正确
Audit 找到真实内容问题
revision plan 正确
release 被合理阻止
```

---

# 17. 修复权限

本次允许修复：

- CLI 接线。
- schema validator。
- module selector。
- executor adapter。
- runtime writer。
- source trace。
- stage boundary。
- test-root isolation。
- structured error。
- coverage calculation。

不允许为了通过：

- 放宽 forbidden reveal。
- 删除节点覆盖要求。
- 把 B 改成 A/S。
- 关闭 manifest。
- fake 改名 real。
- 硬编码预期答案。
- 修改生产资料。
- 手工改 runtime 模型产物。

每次修复后：

```text
相关测试
→ 全量测试
→ 清空旧 test runtime
→ 从头重跑 E2E
```

最多两轮实现修复。超过两轮仍结构失败则停止报告根因，避免无限烧额度。

---

# 18. 推理与额度

父级 Codex Work：

```text
high
```

真实阶段：

```text
Ruler: high
Judgment: high
Generator skeleton: high
Generator rendering: high
Audit: high
```

不要默认极高。

单阶段失败只重跑失败阶段及必要上游，不从头重复全部模型调用。

---

# 19. Runtime Bundle

保留：

```text
tests/runtime/e2e-<run_id>/
├── run-manifest.yaml
├── executor-status.yaml
├── outline/
├── planning/
├── generator/
├── audit/
├── logs/
├── production-manifest-before.yaml
├── production-manifest-after.yaml
├── production-manifest-diff.yaml
└── e2e-summary.md
```

不保存 API key、token、隐藏链式推理或敏感 transport headers。

---

# 20. 最终安全校验

再次运行：

- 全量单元测试。
- retrieval tests。
- multi-story isolation。
- workspace protection。
- runtime not indexed。
- production manifest compare。

若 production manifest 有变化：

```text
PRODUCTION_WRITE_VIOLATION
```

立即恢复并停止，不得声称成功。

---

# 21. 最终报告格式

```markdown
# Codex Self-Run E2E Acceptance

## 总体结果
- status:
- run_id:
- real_executor:
- test_story:
- coordinate:

## Foundation 门禁
- Outline:
- Planning:
- Generator:
- Audit:

## Structural Fake 回归
- command:
- result:

## Real Planning
- Ruler:
- Judgment:
- node coverage:
- node 7:
- node 8:
- merge/compress:
- scene outline missing:

## Real Generator
- skeleton:
- rendering:
- B compression:
- C exclusion:
- S/A authorization:
- unauthorized additions:

## Real Audit
- result:
- highest severity:
- mandatory dimensions:
- evidence completeness:
- release_allowed:
- revision order:
- STOP_BEFORE_REVISION:

## 产物
- runtime bundle:
- skeleton:
- rendered:
- audit report:
- revision plan:

## 生产资料保护
- before manifest:
- after manifest:
- diff:

## 测试结果
- unit:
- retrieval:
- isolation:
- workspace:

## 实现修复
- 无 / 列出真实修复

## 内容问题
- 只列 Audit 实际发现的问题

## 未解决问题
- 无 / 明确说明
```

不得输出隐藏思维过程。

---

# 22. 完成定义

- [ ] 使用隔离 test root。
- [ ] test story 有 active series/volume/chapter。
- [ ] scene outline 缺失。
- [ ] 三层 Stack/provenance 正确。
- [ ] fake 全链通过。
- [ ] 真实 Codex executor 可用。
- [ ] 真实 Ruler/Judgment 完成。
- [ ] 十节点覆盖。
- [ ] 节点 7 信息控制。
- [ ] 节点 8 核心展开。
- [ ] 至少一组合并/压缩。
- [ ] 真实 skeleton/rendering 完成并验证。
- [ ] 真实 Audit 完成。
- [ ] audit-report/revision-plan 合法。
- [ ] STOP_BEFORE_REVISION。
- [ ] 不执行正式 Reviser。
- [ ] runtime 不索引。
- [ ] production History/State/Outline/Canon/DB 不变。
- [ ] 最终报告诚实区分链路问题与内容问题。

---

# 23. 执行原则

```text
先证明结构正确
再运行真实 Codex
先 Planning
后 Generator
最后 Audit
审计失败不等于链路失败
测试正文永不自动入库
```
