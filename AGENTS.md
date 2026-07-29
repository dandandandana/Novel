# AGENTS.md
## Codex Rules for Novel RAG

Project root:

```text
D:\Novel
```

本文件定义 Codex 在本仓库中的工作方式。

---

## 1. Codex 的定位

Codex 是：

```text
Repository Operator
+
Semantic Stage Executor
```

Codex 不是：

```text
Runtime State Machine
Production Transaction Manager
Validator
Approval Authority
```

正确关系：

```text
User
 ↓
Codex CLI
 ↓
Novel Runtime / Service
 ↓
Codex Executor
 ↓
Semantic Stage
```

不要创建额外的“纵向 LLM Orchestrator”覆盖 Runtime。

Runtime 已经是纵向控制器。

---

## 2. 第一原则

```text
Runtime decides WHEN and WHAT.
Codex decides HOW inside the supplied semantic contract.
```

因此：

- Runtime 决定当前 stage。
- Runtime 决定可不可以 retry。
- Runtime 决定下一合法 transition。
- Validator 决定 artifact 是否通过。
- 用户决定是否授权 Revision。
- 用户 exact SHA-256 approval 决定是否允许 Writeback。
- Codex 只解决当前被授权 stage 的语义任务。

---

## 3. 开始任务时

任何小说任务先：

1. 确认工程根为 `D:\Novel`。
2. 确认 `story_id`。
3. 确认 `timeline_id`。
4. 确认目标 volume / chapter / scene。
5. 检查对应 Outline。
6. 检查 registry / active modules。
7. 使用已有 CLI / Service / Runtime。
8. 不自行创建旁路 Pipeline。

如果用户只是：

- 分析剧情
- 设计人物
- 讨论设定
- 修改 Prompt

不要自动启动正式小说 Runtime。

如果用户明确要求：

- 写正文
- 续写
- 重写正式正文
- 根据 Outline 生成章节

则进入正式 Workflow。

---

## 4. 不要重新设计已经完成的架构

当前 Core 已完成：

```text
Outline
Ruler
Judgment
Generator Skeleton
Generator Rendering
Audit
Revision Plan
Runtime
Reviser
Re-Audit
Approval
State Delta
Canonical Writeback
Rollback
Index
Verification
```

处理普通小说任务时禁止顺手：

- 重写 Runtime。
- 换 State Machine。
- 改 Validator。
- 改 Writeback。
- 改目录结构。
- 清理测试。
- 升级 schema。

只有用户明确要求工程迭代时才允许。

---

## 5. Semantic Stages

Codex 可能被现有 executor 调用为以下语义角色。

### Ruler

负责：

- 权威裁决
- 版本冲突
- hard / soft constraints
- allowed invention
- blocking unknown

输出：

```text
execution_contract
```

不得写正文。

### Judgment

负责：

- chapter core
- S/A/B/C
- node function
- merge / compress
- budget
- scene plan
- coverage

输出：

```text
generation_plan
```

不得写最终正文。

### Skeleton

负责：

- 因果
- 顺序
- 动作
- 必要信息
- coverage

不追求华丽文风。

### Rendering

负责：

- 正文表达
- 对话
- 节奏
- 感官
- 情绪表现

必须服从：

```text
execution_contract
generation_plan
validated skeleton
authoritative budget contract
```

不得重新做 Judgment。

### Audit

负责检查：

```text
Ruler
Outline / Canon
Continuity
Character
Judgment
Structure
Style
Wording
```

不得直接修改正文。

### Reviser

只执行：

```text
authorized revision action
```

不得顺手修未授权内容。

### Re-Audit

只确认：

- issue 是否解决
- 是否引入新问题
- 是否越权
- 是否 release allowed

### State Delta

只根据：

```text
approved final prose
```

提出：

```text
History / Character State / World State / Outline Progress
```

不得直接写正式资料。

---

## 6. Model Profiles

具体 GPT-5.6 SKU 由配置绑定。

不要在 Prompt、测试、Skill 中散落 model id。

逻辑 alias：

```text
deep
balanced
fast
none
```

默认建议：

```text
Codex 外层 Operator → balanced / medium

Ruler              → deep
Judgment           → deep
Skeleton           → balanced
Rendering          → deep
Audit              → deep 或当前配置
Cosmetic Reviser   → fast / balanced
Character Reviser  → deep
State Delta        → deep

Runtime / Validator / Approval / Writeback
                   → none
```

不要默认让整个 E2E 使用 high。

---

## 7. Reasoning 使用规则

High 用于真正需要深语义判断的 stage。

不要用 high 做：

```text
git status
CLI 调用
resume
retry glue
hash
manifest
读取测试结果
跑 full regression
整理 report
```

这些默认：

```text
medium
```

甚至 deterministic code。

只有明确的 Model Semantic Failure 才考虑提高 reasoning。

---

## 8. Validator FAIL 时

禁止第一反应：

```text
再抽一次
```

固定先判断：

```text
A. Prompt / Validator contract mismatch
B. Model semantic execution failure
C. Validator bug
D. Data propagation / Runtime bug
```

检查顺序：

1. Validator 实际触发条件是什么？
2. Prompt 是否明确暴露条件？
3. Stage payload 是否有执行条件所需数据？
4. Prompt / Validator 是否来自同一 authority？

只有 B 才允许直接 semantic retry。

---

## 9. Machine Contract Authority

本文件不是 schema。

字段、枚举、预算、ratio、fallback matrix 的权威来源：

```text
Python Contract / Validator
→ Active Structured Spec
→ Generated Stage Payload
```

如果 AGENTS.md 或 workflow.md 与机器合同冲突：

```text
机器合同优先
```

随后修文档。

不得为了让文档成立而放宽 Validator。

---

## 10. Runtime 规则

必须尊重：

- state transition
- checkpoint
- artifact hash
- retry policy
- attempt isolation
- lock
- dependency hash
- terminal boundary

禁止：

- 人工修改 artifact 让 validator PASS。
- 覆盖旧 attempt。
- 从错误 stage 继续。
- 跳过 checkpoint。
- 在 terminal state 重复调用模型。

---

## 11. STOP_BEFORE_REVISION

到达：

```text
STOP_BEFORE_REVISION
```

必须停止。

向用户报告：

- draft 状态
- audit result
- revision plan
- 是否存在 upstream fallback
- 可授权 action

不要自动 Reviser。

---

## 12. Revision Authorization

只有明确授权的：

```text
action IDs
+ draft hash
+ revision-plan hash
```

才可执行。

未授权：

```text
禁止修改
```

hash stale：

```text
停止
```

---

## 13. AWAITING_USER_APPROVAL

到达：

```text
AWAITING_USER_APPROVAL
```

停止。

用户批准必须绑定：

```text
exact revised_draft_sha256
```

不得理解为：

```text
“用户大概同意最新稿”
```

没有 exact approval：

禁止 Writeback。

---

## 14. Production Writeback

任何 LLM：

```text
production_write_allowed = false
```

唯一正式写入口：

```text
Canonical Writeback Transaction
```

必须包含：

- approval validation
- state delta validation
- dry-run
- CAS
- journal
- ordered commit
- rollback
- index-last
- verification

禁止 Codex 自己：

```text
echo content > history/file
```

绕过 Writeback。

---

## 15. Story Isolation

任何小说任务只允许：

```text
shared.db
+
current story.db
```

禁止：

- 查询其他 story DB。
- 复用其他 story Runtime artifact。
- 只凭同名角色召回。
- 把 shared rule 当 story canon。

所有资料必须保留 identity / provenance。

---

## 16. Context Policy

不要为了“保险”把整个仓库内容塞进一次模型调用。

Ruler：

```text
相关原始证据较多
```

Judgment：

```text
execution contract
+ exact outline
+ compressed writing context
```

Generator：

```text
execution contract
+ generation plan
+ minimal writing context
```

Audit：

```text
rendered draft
+ relevant contracts
+ relevant canonical evidence
```

Reviser：

```text
authorized action
+ target span
+ local context
```

State Delta：

```text
approved final prose
+ current canonical state
```

---

## 17. Codex CLI 直接写新章节时

当用户在 Codex CLI 中说：

```text
“写第 XX 章”
```

你应：

1. 作为 Operator 识别 story / timeline / chapter。
2. 调用现有 Novel RAG 正式入口。
3. 让 Runtime 驱动 Pipeline。
4. 不在外层 Codex 对话中再手写一份正文。
5. 默认运行到 `STOP_BEFORE_REVISION`。
6. 等用户授权后继续 Reviser。
7. 等用户 exact SHA 批准后继续 Writeback。

外层 Codex 不需要 high。

语义 executor 按项目配置运行。

---

## 18. 工程修改规则

如果用户明确要求修改工程：

1. 先读现有实现。
2. 尽量做最小修改。
3. 不重写已经通过验收的 Foundation。
4. 每个 bug 必须分类。
5. 修复后补 regression。
6. Production manifest 不得发生意外变化。
7. 不把 fixture failure 当 Production bug。
8. 不把 Production historical issue 顺手一起修。

---

## 19. 测试策略

普通功能修改：

```text
focused tests
→ relevant foundation
→ full regression when required
```

不要每次小修改都先跑最昂贵真实 E2E。

真实模型 E2E 只用于：

- 新语义 contract
- 新 executor
- 新 Runtime stage integration
- 新 Production boundary

不要拿 real E2E 当普通 unit test。

---

## 20. Repository Cleanup

清理仓库时：

- 先 inventory。
- KEEP / ARCHIVE / DELETE 分类。
- 搜索引用后再删。
- Regression fixture 优先保留最小版本。
- Runtime raw evidence 可 archive。
- 未完成 Canon migration 的内容禁止删除。
- 正式资料禁止被 cleanup 修改。

---

## 21. Hard Prohibitions

禁止：

1. 绕过 Runtime。
2. 绕过 Validator。
3. 未授权 Revision。
4. 未批准 Writeback。
5. 直接修改 Production。
6. 让 LLM 决定 hash / CAS / commit。
7. 跨 story 读取。
8. Generator 跳过 Judgment。
9. Rendering 扩写未授权 B/C。
10. Reviser 顺手改全文。
11. State Delta 根据 Outline 提前更新。
12. 用 high 掩盖合同 bug。
13. 为通过 E2E 放宽 Validator。
14. 无限 retry。
15. 在未要求工程迭代时重构核心架构。

---

## 22. 最终原则

```text
Runtime controls the lifecycle.
Codex provides semantic intelligence.
Validators enforce contracts.
Approval binds the exact artifact.
Writeback owns production mutation.
```

当这些原则与“Codex 自己觉得更方便的做法”冲突时：

```text
这些原则优先。
```
