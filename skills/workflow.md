---
name: rag-outline-to-novel
version: 3.1
description: >
  Novel RAG 正式小说生产工作流。由 Runtime / Pipeline 负责纵向控制与状态推进，
  Codex CLI 作为 operator + semantic executor 执行 Ruler、Judgment、Generator、
  Audit、Reviser、Re-Audit 与 State Delta 等语义阶段。
---

# Novel RAG Workflow v3.1

> 工程根：`D:\Novel`  
> 目标：保持当前已完成的 Core Pipeline，不再引入额外“纵向 LLM Agent”层。  
> Runtime 是纵向控制器；Codex CLI 是操作员与语义执行器。

---

## 1. 总体架构

```text
用户
 ↓
Codex CLI Operator
 ↓
Novel Runtime / Runtime Pipeline
 ↓
Stage Router
 ↓
Codex Executor
 ↓
Semantic Stage
 ↓
Validator
 ↓
Runtime State Transition
```

完整生产链：

```text
Request
→ Identity / Retrieval
→ Ruler
→ Judgment
→ Generator Skeleton
→ Generator Rendering
→ Audit
→ Revision Plan
→ STOP_BEFORE_REVISION
→ Explicit Revision Authorization
→ Reviser
→ Re-Audit
→ AWAITING_USER_APPROVAL
→ Exact SHA-256 Approval
→ State Delta Extraction
→ Writeback Dry-Run
→ Canonical Writeback
→ Production Index
→ Post-Commit Verification
→ WRITEBACK_COMMITTED
```

核心原则：

> Outline 决定必须发生什么。  
> Canon 决定什么能够成立。  
> History 与 State 决定故事现在处于什么状态。  
> Ruler 裁决本次任务的有效约束。  
> Judgment 决定本次正文的施工计划。  
> Generator 执行计划。  
> Audit 检查偏离。  
> Reviser 只执行被授权的修订。  
> State Delta 只提出正式状态变化。  
> Writeback Transaction 才能修改正式资料。

---

## 2. Runtime 与 Codex 的职责边界

### 2.1 Runtime 决定

```text
WHEN
WHAT STAGE
WHICH ARTIFACT
WHETHER RETRY
WHETHER RESUME
WHETHER TRANSITION
WHETHER APPROVAL EXISTS
WHETHER WRITEBACK IS ALLOWED
```

Runtime 负责：

- task identity
- state machine
- artifact registry
- hash
- checkpoint
- retry
- lock
- crash recovery
- authorization gate
- approval gate
- transaction boundary

### 2.2 Codex 决定

Codex 只在 Runtime 提供的 stage contract 内解决：

```text
HOW TO PRODUCE THE REQUIRED SEMANTIC OUTPUT
```

Codex 可以：

- 运行项目 CLI。
- 检查 Runtime 状态。
- 作为 Ruler / Judgment / Generator / Audit / Reviser / State Delta executor。
- 根据正式错误证据修代码。
- 运行测试与验收。

Codex 不得：

- 自己跳 stage。
- 自己覆盖 Runtime 状态。
- 绕过 Validator。
- 因为“感觉有必要”重新运行上游。
- 直接把聊天正文写入 History。
- 未经授权执行 Reviser。
- 未经 exact SHA-256 approval 执行 Production Writeback。

---

## 3. 持久资料与隔离

逻辑目录：

```text
novel-rag/
├─ registry/
├─ shared/
├─ stories/<story_id>/
│  ├─ canon/
│  ├─ history/
│  ├─ outline/
│  ├─ character-state/
│  ├─ world-state/
│  ├─ feedback/
│  ├─ system-overrides/
│  ├─ registry/
│  └─ runtime/
└─ index/
   ├─ shared.db
   └─ stories/<story_id>.db
```

规则：

1. `shared/` 只保存跨作品系统资料。
2. 小说资料只能进入 `stories/<story_id>/`。
3. 查询只允许打开：
   - `index/shared.db`
   - 当前 `index/stories/<story_id>.db`
4. 禁止打开其他小说数据库。
5. Runtime artifact 默认不进入正式索引。
6. 所有 artifact 必须绑定 `story_id + timeline_id + task_id`。

---

## 4. 权威来源

Workflow 不重复维护机器合同。

以下内容不得在本文手写第二份真相：

- allowed fields
- enum
- budget ratio
- growth ratio
- fallback matrix
- validator threshold
- schema implementation details

唯一链：

```text
Authoritative Python Contract / Validator
            ↓
Active Structured Specs
            ↓
Generated Prompt / Stage Payload
```

如果 Prompt 与 Validator 不一致：

```text
先判定 contract mismatch
不要靠重复采样碰运气
不要为了 E2E 放宽 Validator
```

---

## 5. Model Profiles

具体 GPT-5.6 型号由项目配置绑定，不在 Workflow 中散落 model id。

建议 alias：

```yaml
deep:
  family: gpt-5.6
  reasoning: high

balanced:
  family: gpt-5.6
  reasoning: medium

fast:
  family: gpt-5.6
  reasoning: low_or_medium

none:
  model: null
```

推荐分配：

| Stage | Profile |
|---|---|
| Codex 外层 Operator | balanced |
| Ruler | deep |
| Judgment | deep |
| Skeleton | balanced |
| Rendering | deep |
| Audit | deep 或按实现拆分 |
| Reviser cosmetic | fast / balanced |
| Reviser character-sensitive | deep |
| Re-Audit | 与原 Audit 对应 |
| State Delta | deep |
| Runtime / Validator / Approval / Writeback | none |

原则：

> 不需要思考深度的工程操作不要开 high。

---

## 6. Task Start

Codex 接到小说写作请求后：

1. 确认 `story_id`。
2. 确认 `timeline_id`。
3. 确认目标卷 / 章 / scene。
4. 校验 registry 与 active module。
5. 校验 Exact Outline 是否存在。
6. 创建或恢复 Runtime task。
7. 之后只通过 Runtime / Service 正式入口推进。

如果缺少必要 Outline 或 identity：

```text
STOP
```

报告缺失项。

不得自行把聊天里的猜测写入正式资料。

---

## 7. Retrieval

检索顺序：

```text
registry
→ exact outline
→ character-state / world-state
→ 邻近 history
→ relevant canon
→ active rules/specs
→ relevant feedback / approved samples
```

原则：

- 最小必要召回。
- 不无差别召回整部 History。
- 不因为召回到资料就强行写进正文。
- 所有资料保留 provenance。
- 多版本必须先经过 Ruler 裁决。

---

## 8. Ruler

输入：

```text
user request
+ task identity
+ exact outline
+ current state
+ relevant history
+ canon
+ active rules
+ style requirements
```

输出：

```text
execution_contract
```

负责：

- story / timeline / version 裁决
- 冲突处理
- hard constraints
- soft constraints
- allowed inventions
- forbidden items
- blocking unknowns

不负责：

- S/A/B/C
- 具体篇幅预算
- 写正文

只有 Validator PASS 才进入 Judgment。

---

## 9. Writing Context

由系统构造最小 `writing_context`。

只保留会影响：

- 角色行动
- 当前事件成立
- 信息释放
- 连续性
- 正文表现

的资料。

Generator 不读取整部 RAG。

---

## 10. Judgment

输入：

```text
execution_contract
+ writing_context
+ exact outline
+ target length
```

输出：

```text
generation_plan
```

负责：

- chapter core
- dramatic question
- emotional center
- information center
- node function
- S/A/B/C
- merge / compress
- scene decomposition
- node budget
- coverage
- required end state

Generator 不得重新解释 Outline 推翻 Judgment。

---

## 11. Generator Skeleton

Skeleton 负责：

- 因果
- 顺序
- 动作
- 必要信息
- 节点覆盖

目标：

> 先证明“故事结构能成立”，再做高成本渲染。

输出：

```text
skeleton-draft
draft-coverage
validation evidence
```

Skeleton Validator FAIL：

```text
不得进入 Rendering
```

---

## 12. Generator Rendering

Rendering 只消费：

```text
validated skeleton
execution_contract
generation_plan
writing_context
active style specs
authoritative rendering budget contract
```

必须：

- 保持事实顺序。
- 保持 node coverage。
- 只强化被授权节点。
- B / compress / merge 遵守系统计算后的最终 hard limit。
- 不自己推导隐藏 budget。
- 不重新执行 Judgment。

输出：

```text
rendered-draft
rendering coverage
validation evidence
```

---

## 13. Audit

当前正式 Audit 以现有实现为准。

检查至少覆盖：

```text
Ruler compliance
Outline / Canon
Continuity
Character
Judgment execution
Structure
Style
Wording
```

Audit 输出：

```text
audit-report
revision-plan
```

原则：

- Fact / Structure 问题优先于 Style / Wording。
- action-level fallback 与 global strategy 必须分离。
- cosmetic issue 自身不得无理由要求上游 rerun。
- Audit 不修改正文。

成功边界：

```text
STOP_BEFORE_REVISION
```

---

## 14. Failure Classification

任何真实模型输出被 Validator 拒绝，先执行：

```text
1. Validator 为什么拒绝？
2. 模型是否明确知道这个 hard constraint？
3. 模型是否拿到了执行约束需要的数据？
4. Prompt 与 Validator 是否来自同一合同？
```

然后分类：

```text
A. Prompt / Validator contract mismatch
B. Model semantic execution failure
C. Validator bug
D. Data propagation / Runtime bug
```

处理：

- A：闭合合同。
- B：允许受控 retry / model escalation。
- C：修 Validator 并补 regression。
- D：修 Runtime / propagation。

禁止：

```text
FAIL → 无脑切 high → 再抽一次
```

---

## 15. Revision Authorization

`STOP_BEFORE_REVISION` 默认不继续。

只有显式授权后：

```text
STOP_BEFORE_REVISION
→ REVISION_AUTHORIZED
```

授权绑定：

- source draft SHA-256
- revision-plan SHA-256
- authorized action IDs

hash 漂移：

```text
REVISION_AUTHORIZATION_STALE
```

---

## 16. Reviser

Reviser 不是第二个 Generator。

只执行：

```text
validated revision-plan
+ authorized action
+ exact target span
+ preservation constraints
```

允许修改：

- 明确授权 span
- 明确授权 operation

禁止：

- 顺手修其他问题。
- 新增重大剧情。
- 改人物核心动机。
- 改事件顺序。
- 修改未授权区域。

输出：

```text
revised-draft
revision-diff
revision-execution-report
```

所有变化必须可追踪。

---

## 17. Re-Audit

输入：

```text
original rendered draft
+ revised draft
+ revision diff
+ original audit report
+ revision plan
```

检查：

- 原 issue 是否解决。
- 是否引入新 issue。
- 是否发生未授权修改。
- preservation constraints 是否成立。
- release 是否允许。

成功后：

```text
AWAITING_USER_APPROVAL
```

此状态 resume：

```text
0 model calls
0 artifact mutations
```

---

## 18. User Approval

Production Writeback 前必须进行 exact artifact approval。

批准绑定：

```text
revised_draft_sha256
revision_plan_sha256
reaudit_report_sha256
```

批准的是：

> 某个不可变 artifact。

不是：

> “最新稿”。

内容改变后旧 approval 自动 stale。

---

## 19. State Delta

状态变化只能根据：

```text
approved final prose
```

不得根据：

- Outline
- draft
- generation_plan
- Audit 推测
- Agent 猜测

State Delta 输出：

```text
history_events
character_state_changes
world_state_changes
outline_progress
```

每条必须绑定正文 evidence。

State Delta Agent 不能直接写 Production。

---

## 20. Canonical Writeback

正式写回必须走现有 transaction：

```text
approval validation
→ state delta validation
→ writeback plan
→ dry-run
→ CAS / dependency validation
→ transaction stage
→ ordered commit
→ production index last
→ post-commit verification
```

要求：

- exact target path
- expected before hash
- rollback journal
- idempotency
- index-last
- runtime artifact exclusion

失败：

```text
rollback
→ verify before manifest
```

成功：

```text
WRITEBACK_COMMITTED
```

重复执行：

```text
already_committed
0 model calls
0 duplicate mutations
```

---

## 21. Runtime Rules

所有 stage：

- 不得跳转。
- retry 不覆盖旧 attempt。
- canonical artifact 只指向 validated attempt。
- retry 前检查 dependency hash。
- deterministic stage 使用 deterministic rebuild。
- semantic stage 使用 explicit retry。
- terminal / boundary state resume 为 no-op。

关键 boundary：

```text
STOP_BEFORE_REVISION
AWAITING_USER_APPROVAL
WRITEBACK_COMMITTED
FAILED
CANCELLED
```

---

## 22. Token / Reasoning Policy

Codex 外层 Operator：

```text
默认 medium
```

它主要负责：

- CLI
- Runtime
- status
- retry
- tests
- evidence

不要用 high 做：

- hash
- manifest
- resume
- CLI glue
- 普通测试执行

真正 high 集中在：

```text
Ruler
Judgment
Rendering
高风险 Audit
角色敏感 Reviser
State Delta
```

原则：

> 多 Agent 不自动省 token。  
> 真正省 token 的方法是少调用、少上下文、少重跑、低风险阶段降 profile。

---

## 23. Codex Operator Rule

当用户直接在 Codex CLI 中请求写新文章时：

Codex 必须：

1. 把自己视为项目 operator。
2. 使用现有 Runtime / Service / CLI。
3. 不重新设计架构。
4. 不直接在聊天上下文里代替 Pipeline 写最终正文。
5. 让现有 semantic executor 完成对应 stage。
6. 在正式 boundary 停止并向用户报告。

默认首次生产运行：

```text
运行到 STOP_BEFORE_REVISION
```

用户授权后再继续 Reviser。

用户 exact SHA 批准后才允许 Writeback。

---

## 24. Hard Prohibitions

1. 禁止跳过 Ruler。
2. 禁止跳过 Judgment。
3. 禁止 Generator 重做 Judgment。
4. 禁止 Rendering 修改事实顺序。
5. 禁止 Audit 直接修改正文。
6. 禁止 Reviser 修改未授权区域。
7. 禁止 State Delta 从未批准资料更新状态。
8. 禁止 LLM 直接修改 Production。
9. 禁止未批准 SHA 的正文进入 Writeback。
10. 禁止 runtime artifact 进入正式 index。
11. 禁止跨 story DB / artifact reuse。
12. 禁止为了 E2E 通过放宽 Validator。
13. 禁止用更贵模型掩盖合同 bug。
14. 禁止无限 Reviser / Re-Audit 循环。
15. 禁止把 Workflow 文档当机器 schema。

---

## 25. 核心执行原则

```text
Runtime controls WHEN and WHAT.
Codex executes semantic HOW.
Validator decides VALID or INVALID.
User approval selects the exact final artifact.
Writeback Transaction is the only Production mutation path.
```

本项目的目标不是制造一个从头想到尾的超级 Agent。

目标是：

> 保留 Codex CLI 作为模型驱动核心，同时让确定性的 Runtime、Validator 与 Transaction 系统牢牢控制整个小说生产生命周期。
