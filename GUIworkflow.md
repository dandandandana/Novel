# Goal: Novel GUI Middleware Foundation v0.1

Project root:

D:\Novel

Parent reasoning:

medium

==================================================
0. Goal
==================================================

当前 Novel RAG Core 已完成：

- Registry / Story Isolation
- Hierarchical Outline
- Ruler
- Judgment
- Skeleton
- Rendering
- Audit
- Revision Plan
- Runtime Orchestrator
- Retry / Resume / Lock / Checkpoint
- Reviser
- Re-Audit
- Exact Draft Approval
- State Delta
- Canonical Writeback
- Rollback
- Idempotency
- Production Verification

下一阶段准备实现 GUI。

本 Goal 不实现 GUI。

本 Goal 实现：

Novel GUI Middleware

即：

GUI-facing Application Service / Gateway

用于在：

GUI

与：

Novel Service
Novel Runtime
Registry / Canon / Index
Canonical Writeback

之间提供稳定的：

- Query
- Command
- Presentation
- Capability Projection
- Scope Guard
- Snapshot / Conflict Protection
- Event Bridge
- Developer Diagnostics

核心目标：

GUI 不直接依赖 Runtime artifact、YAML 路径、SQLite 文件、
Stage internals、Checkpoint 或内部状态机实现。

==================================================
1. Architecture
==================================================

目标结构：

GUI
 ↓
Transport Adapter
 ↓
Novel GUI Middleware
 ├─ Query Service
 ├─ Command Gateway
 ├─ Presenter
 ├─ Capability Projection
 ├─ Scope Guard
 ├─ Snapshot / Conflict Guard
 ├─ Event Bridge
 └─ Developer Diagnostics
 ↓
Existing Novel Service / Runtime
 ↓
Novel RAG Core

Transport Adapter 可未来使用：

- HTTP
- SSE
- WebSocket
- IPC
- Tauri
- Electron
- PySide
- CLI

Middleware Core 不得依赖具体 Transport。

严格原则：

Runtime controls lifecycle.

Middleware translates lifecycle.

GUI renders lifecycle.

==================================================
2. Three Hard Principles
==================================================

必须遵守：

Capability is projection, not authority.

Event is notification, not authority.

Middleware is translation, not orchestration.

具体含义：

1. Runtime / Core 决定合法 Command。
2. Middleware 只把 authoritative capabilities 映射成 GUI action。
3. Middleware 不维护 Runtime transition table。
4. Event 不作为 Runtime truth source。
5. Snapshot 才是 GUI 当前状态的权威观察。
6. Middleware 不创建第二套 lifecycle。

==================================================
3. Authority Matrix
==================================================

实现前创建：

docs/gui-middleware-authority-matrix.md

至少明确：

Concern:
Story / Timeline ownership

Authority:
Registry / Core Service


Concern:
Current active task

Authority:
Runtime / Core Service


Concern:
Runtime state

Authority:
Runtime


Concern:
Legal commands

Authority:
Runtime capability contract


Concern:
Artifact validity

Authority:
Validator


Concern:
Draft identity

Authority:
Artifact SHA-256


Concern:
Revision authorization

Authority:
Existing Revision Authorization contract


Concern:
Draft approval

Authority:
Existing exact approval contract


Concern:
Production effect

Authority:
Writeback / Verification evidence


Concern:
Production mutation

Authority:
Canonical Writeback


Concern:
GUI display status

Authority:
Middleware Presenter


Concern:
GUI labels / icons / descriptions

Authority:
Middleware


Concern:
Selected historical task

Authority:
GUI session only


Concern:
Bookshelf cache

Authority:
None.
Disposable read model only.


Concern:
Event notification

Authority:
Event Bridge


Concern:
Event truth

Authority:
None.
Snapshot remains authoritative.

==================================================
4. Phase 0 — Core Contract Discovery
==================================================

这是本 Goal 的第一执行阶段。

在写 Middleware contract 前，先只读检查现有实现。

至少检查：

novel_rag/service.py
novel_rag/runtime.py
novel_rag/runtime_service.py
novel_rag/runtime_pipeline.py
novel_rag/revision.py
novel_rag/writeback.py
novel_rag/writeback_runtime.py
novel_rag/codex_executor.py

以及相关：

contracts
validators
tests
runtime fixtures
approval/writeback fixtures

生成：

docs/gui-core-contract-discovery.md

必须回答：

1. Runtime 当前 Snapshot 能提供什么？
2. 当前 active task 如何确定？
3. 一个 chapter 是否可能存在多个 task？
4. Core 当前是否有 active/current task pointer？
5. Runtime 当前如何表达 legal commands？
6. Runtime 是否已有 capability API？
7. Retry policy 从哪里获得？
8. Resume / Cancel 的正式入口是什么？
9. Revision authorization 的正式入口是什么？
10. Revision authorization 精确绑定哪些 artifact/hash？
11. Approval 的正式入口是什么？
12. Approval 精确绑定哪些 hash？
13. State Delta 在 Approval 后如何启动？
14. Canonical Writeback 当前真正的机器边界是什么？
15. Runtime 当前是否存在第二次 writeback confirmation？
16. 是否存在 prepare_writeback / commit_writeback 之类正式 Command？
17. Verification result 当前有哪些结构化字段？
18. Production effect 当前能否被权威证明？
19. Artifact identity 当前如何表示？
20. Checkpoint identity 当前如何表示？
21. Runtime 是否已有 monotonic task version？
22. 是否已有可复用 snapshot/version token？
23. 是否已有 command / operation identity？
24. 当前 Runtime 是否有事件发布能力？
25. 哪些信息只能通过 inspect / artifact registry 获取？
26. 当前 error code 有哪些正式结构？
27. Story / timeline ownership 当前在哪里验证？

输出时分类：

EXISTING
PARTIAL
MISSING
NOT_APPLICABLE

不得根据 Architecture Draft 猜测现有 Core 已经支持某能力。

==================================================
5. Discovery Gate
==================================================

完成 Core Contract Discovery 后：

先生成：

gui-middleware-gap-analysis.yaml

至少包含：

capability:
  current_support:
  required_adapter:
  core_change_required:

snapshot:
  current_support:
  required_adapter:
  core_change_required:

active_task:
  ...

approval:
  ...

writeback:
  ...

verification:
  ...

events:
  ...

如果某项需要修改 Core：

必须判断：

A. 只是暴露现有权威信息
B. 需要新增薄查询接口
C. 会改变 Runtime semantics

允许：

A
B

禁止未经用户授权直接执行：

C

如果 GUI 设计与 Runtime machine contract 冲突：

以 Runtime 为准。

不得为了 GUI 文档去改 Runtime 生命周期。

==================================================
6. Recommended Code Boundary
==================================================

优先新增独立 Middleware 包。

建议：

novel_rag/gui_middleware/

第一版可以保持较少文件：

gui_middleware/
├─ application_service.py
├─ contracts.py
├─ queries.py
├─ commands.py
├─ presentation.py
├─ capabilities.py
├─ scope_guard.py
├─ snapshot.py
├─ events.py
└─ diagnostics.py

如果实现后确实过大，再拆：

queries/
commands/
presenters/
contracts/
events/
scope/

不要一开始过度工程。

Transport 不放进 Middleware Core。

未来 Transport 建议独立：

novel_rag/gui_api/

或：

gui_api/

==================================================
7. Query / Command Separation
==================================================

Query 必须只读。

建议第一版 Queries：

list_books()
get_book_home()
list_chapters()
get_chapter_workspace()
get_review_view()
get_revision_view()
get_approval_view()
get_writeback_view()
get_task_snapshot()
get_developer_snapshot()

Command 必须表达用户意图。

建议：

start_chapter()
resume_task()
cancel_task()
retry_task()
authorize_revision()
approve_draft()

Writeback Command：

只能暴露现有 Runtime machine contract 实际存在的 Command。

如果 Core 当前没有第二次：

commit_writeback

授权边界：

Middleware 不得自行创造。

禁止使用模糊万能 Command：

continue

来绕过用户边界。

==================================================
8. GUI Contracts
==================================================

定义稳定 GUI Contracts。

至少：

BookshelfView
BookHomeView
ChapterDirectoryView
ChapterWorkspaceView
TaskSnapshotView
ReviewView
RevisionView
ApprovalView
WritebackView
ActionCapability
PresentedError
ProductionEffectView
DeveloperSnapshot

每个 Contract 必须包含：

schema_version

并定义：

- required fields
- optional fields
- unknown-field policy
- enum fallback

未知字段：

允许忽略。

未知危险状态 / action：

默认：

disabled

GUI 文案：

状态需要新版客户端支持。

不得：

猜测合法操作。

==================================================
9. Contract Generation
==================================================

优先从 Python contract 生成：

JSON Schema
或
frontend type definition

不要让：

Python
Frontend

分别维护两套相同 enum。

如果第一版不生成 frontend type：

至少实现 JSON Schema export test。

==================================================
10. Bookshelf Isolation
==================================================

Bookshelf 是跨作品展示页面。

但不得为了展示书架：

遍历打开所有 story.db。

书架只允许读取：

1. Global story registry
2. Disposable GUI Read Model
3. Per-story published summary

推荐：

registry/stories.yaml
→ identity

GUI Read Model
→ cover
→ tags
→ recent opened
→ published summary

打开具体作品之后：

才允许：

shared.db
+
current story.db

禁止：

Bookshelf
→ loop all stories
→ open every story DB

如果某字段无法在安全全局元数据中获得：

例如：

精确总字数
精确待审阅数量
当前章节

允许：

unknown
lazy
stale summary

不得破坏隔离来追求书架即时完整数据。

==================================================
11. Published Story Summary
==================================================

如果需要 Bookshelf 摘要：

实现可丢弃的 summary publication。

例如：

story_id
title
current_position
word_count
working_summary
updated_at
source_snapshot
stale

生成路径：

single story scope
→ generate summary
→ publish disposable summary
→ bookshelf aggregate

Read Model 不是 authority。

删除后必须能够重建。

==================================================
12. Scope Guard
==================================================

所有作品内 Query / Command 必须显式绑定：

story_id
timeline_id

并验证：

story exists

timeline belongs to story

task belongs to story/timeline

artifact belongs to task

revision plan belongs to task

approval belongs to task

draft belongs to task

禁止 GUI 传入：

filesystem path
database path
D:\Novel\...
shared.db
story.db
artifact file path

GUI 只能传：

logical IDs
opaque tokens
approved contract fields

==================================================
13. Chapter Multi-Task Model
==================================================

一个 Chapter 允许存在多个历史任务。

必须区分：

active_task_id

与：

selected_task_id

定义：

active_task_id

来自：

Runtime / Core authority

表示：

当前真正活动的工作任务。


selected_task_id

来自：

GUI session

表示：

用户当前正在查看的任务。

例如：

active_task_id:
task-new-02

selected_task_id:
task-old-failed-01

允许：

用户查看旧失败任务。

但修改性 Command：

默认只能针对 authoritative active/current task。

除非 Core 明确允许操作历史 task。

Middleware 不得通过：

last_modified
latest task directory
lexicographic order

猜当前 active task。

如果 Core 无法唯一确定：

返回：

ACTIVE_TASK_AMBIGUOUS

不要猜。

==================================================
14. Chapter Status Model
==================================================

章节状态至少拆：

canonical_status

working_status

例如：

canonical_status:
none | committed

working_status:
idle
outline_only
preparing
generating
reviewing
revising
awaiting_approval
saving
failed
unknown

最终：

display_status

由 Presenter 生成。

示例：

canonical_status = committed
working_status = failed

GUI 应表达：

已有正式版本。
当前工作任务遇到技术问题。

不得把正式状态和临时工作状态压成一个字段。

==================================================
15. Capability Projection
==================================================

这是硬边界。

正确流程：

Runtime Snapshot
→ authoritative capabilities
→ Middleware presentation mapping
→ GUI allowed_actions

Middleware 可以添加：

label
description
icon
confirmation message
danger level
UI grouping

Middleware 不得：

从 Runtime state 独立推导合法 command。

禁止：

if state == STOP_BEFORE_REVISION:
    authorize_revision = true

除非该 capability 本身来自 Runtime authoritative contract。

硬约束：

Middleware MUST NOT maintain a Runtime-state-to-command legality matrix.

Command 到达时：

Runtime / Core 必须再次 authoritative validate。

Capability projection 只用于 GUI 展示。

==================================================
16. Snapshot Contract
==================================================

GUI 需要 authoritative Snapshot。

Snapshot 至少聚合：

story identity
timeline identity
task identity
active task
runtime state
checkpoint identity
current artifacts
revision-plan identity
approval identity
runtime capabilities
production effect
updated_at

不要求一次携带所有大型正文内容。

大型内容可使用：

content_ref
content_sha256
preview

==================================================
17. Snapshot Token
==================================================

禁止新建：

Middleware 自增 task_version

优先级：

1. Runtime native snapshot/version token
2. Core shared deterministic Snapshot Contract
3. 如果两者都不存在，再新增 Core-owned deterministic token helper

禁止：

Middleware DB AUTOINCREMENT

作为 authority version。

snapshot_token 至少应绑定当前关键 identity：

task identity
runtime state
checkpoint identity
current draft identity/hash
revision-plan identity/hash
approval identity/hash（存在时）

snapshot_token：

只用于：

stale/conflict detection

不能替代：

draft SHA
approval SHA
artifact SHA
Runtime capability validation
Writeback CAS

Transport 可以映射：

ETag
If-Match

但 Application Service 不依赖 HTTP。

==================================================
18. Stale UI Protection
==================================================

危险操作必须携带：

snapshot_token

以及该操作真正需要的 exact identity/hash。

Revision authorization 至少：

snapshot_token
draft_sha256
revision_plan_sha256
authorized_action_ids

Approval 至少：

snapshot_token
revised_draft_sha256

如果当前 authoritative Snapshot 已变化：

返回：

SNAPSHOT_CONFLICT

如果 Draft 已变化：

APPROVAL_STALE

如果 Revision Plan 已变化：

REVISION_AUTHORIZATION_STALE

不得：

自动把操作应用到最新版本。

==================================================
19. Revision Authorization
==================================================

Middleware 只能接收：

authorized_action_ids

以及 Core 正式要求的：

draft hash
revision-plan hash
snapshot token

不得：

补 action ID
自动勾选 action
允许修改全文
改变 severity
改变 plan

真正授权仍由：

existing Revision Authorization contract

完成。

==================================================
20. Approval
==================================================

Approval Command 必须保持：

exact artifact approval

禁止：

approve_latest = true

禁止：

approve_current_without_hash = true

GUI 普通模式可隐藏完整 SHA。

但 Middleware / Core 必须保留真实 SHA。

稿件发生变化：

旧 Approval 立即 stale。

==================================================
21. Writeback Boundary
==================================================

Middleware 不得提前创造：

prepare_writeback
commit_writeback
writeback_confirm

除非：

active Runtime machine contract

明确存在对应 Command / boundary。

当前 Discovery 必须先确认现有真实流程。

原则：

Exact Approval
→ Existing Runtime-authorized continuation
→ State Delta
→ Canonical Writeback
→ Verification

GUI 可以查看：

Writeback Preview
State Delta Preview
Production Effect

但 Preview：

不自动意味着存在新的确认 gate。

任何新的用户 Writeback 授权边界：

必须先修改 Runtime machine contract。

不得只在 Middleware 创建。

==================================================
22. Production Effect
==================================================

不要让 Presenter 根据 error code 猜：

“正式资料没有被修改”。

定义：

ProductionEffectView

至少：

status:
  verified_unchanged
  commit_verified
  rollback_verified
  pending_verification
  unknown

evidence:
  verification_id
  transaction_id
  manifest_ref
  optional details

只有：

verified_unchanged

Presenter 才可以说：

正式资料没有被修改。

commit_verified：

正式资料已保存并验证。

rollback_verified：

本次操作已回滚并验证。

pending_verification：

正在确认正式资料状态。

unknown：

当前无法确认正式资料状态，请查看开发者诊断。

Safety message 必须是：

evidence projection

不是：

error-code projection。

==================================================
23. Error Contract
==================================================

统一：

PresentedError

至少：

code
message
recoverable
recommended_action
story_id
timeline_id
task_id
production_effect
developer_reference

普通 GUI：

只展示：

message
recommended_action
权威 production safety message

Developer Mode：

再获取详细：

stage
artifact
expected hash
actual hash
attempt
checkpoint
validator result
traceback reference

Python traceback 不直接作为普通用户错误。

==================================================
24. Command Delivery Semantics
==================================================

明确：

GUI → Middleware

at-least-once delivery

Middleware：

request deduplication

Runtime：

authoritative command validation

Writeback：

transaction idempotency

Middleware 不得宣称：

exactly-once execution

==================================================
25. Command ID
==================================================

修改性 Command 使用：

command_id

处理：

double click
network retry
refresh
multi-window
reconnect

相同：

command_id
+
same request_hash

可返回：

已有 Command receipt/result

相同：

command_id
+
different request_hash

必须：

COMMAND_ID_REUSE_CONFLICT

==================================================
26. Command Receipt
==================================================

如果 Core 已有 operation identity：

优先透传和复用。

如果没有，需要 Middleware receipt：

仅用于 GUI command deduplication。

字段建议：

command_id
request_hash
story_id
timeline_id
task_id
command_type

dispatch_state:
  accepted
  dispatched
  resolved

runtime_operation_id
result_ref
created_at
updated_at

不得把 Receipt 演化成：

第二套 Runtime journal
第二套 Writeback journal

==================================================
27. Crash Window
==================================================

必须测试：

Middleware dispatch 成功
→ Runtime 已接受
→ receipt 尚未 resolved
→ Middleware crash

恢复后：

不得直接假设 Runtime 没执行。

优先：

查询 authoritative Runtime state / operation identity。

之后才能判断：

return existing result
recover receipt
reject stale command
safe redispatch

不得承诺底层 exactly-once。

==================================================
28. Event Bridge
==================================================

推荐：

Initial Snapshot
+
Incremental Notification Stream

Event 至少包含：

event_id
sequence
story_id
timeline_id
task_id
event_type
event_source
occurred_at
snapshot_token
changed_fields / references

event_source：

runtime

或：

middleware_observer

如果 Runtime 当前没有原生事件：

允许 Middleware 观察 Snapshot 变化后生成：

UI notification

但必须标记：

event_source = middleware_observer

不得伪装成：

authoritative Runtime domain event。

==================================================
29. Event Delivery Semantics
==================================================

事件：

at-least-once delivery

GUI：

按 event_id 去重。

sequence：

在单 task 范围内单调递增。

如果发现：

duplicate

允许忽略。

如果发现：

sequence gap
out-of-order unrecoverable
stream reconnect uncertain

必须：

重新请求 authoritative Snapshot。

Event 不用于重建 Runtime truth。

==================================================
30. Event Payload Size
==================================================

Event 不携带：

完整正文
完整 Audit
大型 Artifact
大量 Logs

只携带：

identity
notification type
snapshot token
changed field
content reference

大型内容重新 Query。

==================================================
31. Workspace Contract
==================================================

ChapterWorkspaceView 第一版包含：

schema_version

story
timeline
chapter

canonical_status
working_status
display_status

active_task_id
selected_task_id

chapter metadata
outline summary
draft summary/content ref
review summary
revision summary
approval summary

runtime_capabilities
available_actions

snapshot_token
production_effect

developer_available

不要每次刷新 Workspace 都返回：

所有 attempt logs
raw prompt
完整 artifact registry
完整 developer diagnostics

==================================================
32. Lazy Developer Data
==================================================

Developer 内容必须延迟加载。

ChapterWorkspace：

普通首屏。

DeveloperSnapshot：

按需加载。

Raw Artifact：

按需加载。

Attempt Logs：

按需加载。

Prompt Snapshot：

按需加载。

避免每次 Runtime event 都重新发送大型正文和日志。

==================================================
33. Developer Diagnostics
==================================================

Developer Snapshot 可提供：

Lifecycle
Attempts
Artifacts
Validation
Logs
Production Safety

包括：

runtime state
stage
attempt
checkpoint
artifact identity
artifact SHA
dependency hash
validator result
retry policy
approval identity
writeback transaction
verification evidence

只读诊断。

允许的修改性操作：

只能转发现有 Runtime 合法 Command。

严禁提供：

force_transition
skip_validator
edit_artifact
mark_pass
force_writeback
set_runtime_state

==================================================
34. Developer Mode Security
==================================================

即使第一版是本地 GUI：

Developer Mode 也必须显式开启。

Transport 如果采用 HTTP：

优先：

loopback only

并考虑：

local session token
Origin validation

Raw：

Prompt
正文
filesystem path
Hash
logs

不得通过 URL 参数直接暴露。

不接受 GUI 传入 arbitrary filesystem path。

日志默认避免不必要暴露绝对路径和敏感 raw payload。

==================================================
35. Read Model
==================================================

第一版默认：

不新增独立 GUI DB。

优先：

Query Service
→ Existing Core
→ Build GUI Contract on demand

如果后续性能需要：

可新增：

gui-read-model.db

只允许保存：

bookshelf summary
cover metadata
tags
recently opened
UI preference
event cursor
presentation cache

不得保存为 authority：

Canon
Runtime state
Approval
Writeback readiness
legal commands
Production state
Story index

Read Model 丢失后必须可重建。

==================================================
36. Read Model Consistency
==================================================

允许 eventual consistency：

cover
tags
word-count summary
recently opened
bookshelf status summary

危险操作必须实时询问 Core：

runtime capabilities
approval target
revision target
current artifact
writeback readiness
production effect
CAS state

==================================================
37. Transport Neutrality
==================================================

Middleware Core 不实现：

FastAPI endpoint
WebSocket server
SSE HTTP response
React-specific type
Tauri-specific IPC code

本 Foundation 可定义：

transport-neutral contracts

如果需要最小演示：

允许写一个薄 test adapter。

但不实现正式 GUI API Server。

==================================================
38. Tests — Contract Discovery
==================================================

先为 Discovery 输出做验证。

至少确认：

- Runtime state source identified
- Capability source identified
- active task source identified
- Approval source identified
- Writeback boundary identified
- Verification evidence identified
- Snapshot identity ingredients identified

如果某项 unavailable：

明确记录。

不得猜。

==================================================
39. Tests — Isolation
==================================================

至少：

Bookshelf 不遍历打开所有 story DB

story A Query
→ no story B DB

story B Query
→ no story A DB

story/timeline mismatch
→ rejected

task ownership mismatch
→ rejected

artifact ownership mismatch
→ rejected

approval ownership mismatch
→ rejected

cross-story leak
→ zero

==================================================
40. Tests — Capability
==================================================

至少：

Middleware 不存在独立 Runtime transition matrix。

available_actions 来自 Runtime authoritative capability。

Presenter 可修改 label。

Presenter 不改变 command legality。

Runtime capability removed
→ GUI action disappears/disabled

Unknown capability
→ dangerous action disabled

==================================================
41. Tests — Snapshot / Stale
==================================================

至少：

Tab A reads snapshot A
Tab B advances task
Tab A approve
→ stale/conflict

Revision draft stale

Revision plan stale

Approval draft stale

Approval after artifact mutation

Removed/unknown state

Unknown schema enum

结果：

危险操作关闭
+
refresh required

==================================================
42. Tests — Command Idempotency
==================================================

至少：

same command_id + same request
→ deduplicated

same command_id + different request
→ COMMAND_ID_REUSE_CONFLICT

double click

network retry

response lost after Runtime accepted

Middleware crash before receipt resolve

restart with dispatched receipt

Runtime already completed before GUI receives result

不得重复触发 unsafe operation。

==================================================
43. Tests — Events
==================================================

至少：

duplicate event

out-of-order event

sequence gap

reconnect

event stream loss

middleware_observer event

runtime-origin event

Snapshot newer than event

结果必须遵守：

Snapshot authority

==================================================
44. Tests — Production Effect
==================================================

至少：

verified_unchanged
→ safe message allowed

commit_verified
→ committed message allowed

rollback_verified
→ rollback safe message allowed

pending_verification
→ no “unchanged” claim

unknown
→ no safety claim

Runtime/connection failure before verification
→ status not guessed

==================================================
45. Tests — Writeback Boundary
==================================================

检查：

Middleware 是否发明了 Core 不存在的 writeback command。

Expected:

false

Middleware 是否可以直接：

write History
write State
write Canon
update production index

Expected:

all false

Canonical Writeback 仍是唯一 Production mutation path。

==================================================
46. Tests — Multi-Task Chapter
==================================================

至少：

old failed task
+
new active task

active_task_id 正确。

selected_task_id 可以指向 old task。

查看 old task：

允许。

对 old task 发当前修改性 command：

除非 Runtime 明确允许，否则拒绝。

无法确定 active task：

ACTIVE_TASK_AMBIGUOUS

不得根据时间戳猜。

==================================================
47. Tests — Developer Mode
==================================================

Developer Mode OFF：

raw artifact inaccessible
raw prompt inaccessible
raw logs inaccessible
filesystem path inaccessible

Developer Mode ON：

read-only diagnostics available

仍然不能：

force transition
skip validator
force writeback

==================================================
48. Production Safety
==================================================

本 Goal：

真实 Production mutation = forbidden

运行前：

middleware-production-manifest-before.yaml

运行后：

middleware-production-manifest-after.yaml

必须：

Canon NO CHANGES
History NO CHANGES
Outline NO CHANGES
Character State NO CHANGES
World State NO CHANGES
Registry NO CHANGES
Production Index NO CHANGES

如果发生真实 Production diff：

FAIL。

==================================================
49. Testing Strategy
==================================================

本 Foundation 不调用真实 semantic executor。

禁止：

real Codex model E2E
real Ruler call
real Judgment call
real Generator call
real Audit call
real State Delta call

使用：

unit tests
fake executor
existing fixtures
existing Runtime evidence
isolated production-like fixtures

测试顺序：

Middleware focused tests
→ Runtime focused regression
→ Revision / Approval regression
→ Writeback focused regression
→ Story isolation regression
→ full deterministic/unit repository regression

==================================================
50. No Architecture Rewrite
==================================================

本 Goal 不允许：

rewrite Runtime

rewrite Service

rewrite Writeback

change state machine

change validator contract

add second approval boundary

add second writeback boundary

modify semantic prompt contracts

modify production schema

如果 Middleware 需求确实暴露 Core 缺口：

优先新增：

thin authoritative query/capability exposure

而不是重构 Core。

所有 Core semantic change：

STOP
并报告。

==================================================
51. Documentation
==================================================

完成后生成：

docs/gui-core-contract-discovery.md

docs/gui-middleware-authority-matrix.md

docs/gui-middleware-contract.md

docs/gui-middleware-architecture.md

文档只描述：

边界
Authority
Contracts
行为

不要复制完整机器 schema。

==================================================
52. Acceptance Report
==================================================

输出：

# Novel GUI Middleware Foundation v0.1 Acceptance

## Result

PASS / PARTIAL / FAIL


## Core Contract Discovery

runtime snapshot:
active task:
capabilities:
retry:
revision authorization:
approval:
writeback boundary:
verification:
events:
operation identity:


## Authority

duplicated runtime state machine:
duplicated capability matrix:
duplicated validator:
duplicated approval authority:
duplicated writeback authority:

Expected:

all false


## GUI Contracts

bookshelf:
book home:
chapter directory:
workspace:
review:
revision:
approval:
writeback:
developer:
schema compatibility:


## Scope

story isolation:
timeline isolation:
task ownership:
artifact ownership:
approval ownership:
bookshelf isolation:
cross-story leaks:


## Snapshot Safety

snapshot source:
middleware-owned task version:
stale snapshot:
revision stale:
approval stale:
cross-tab stale:

Expected:

middleware-owned task version = false


## Capability

runtime authority:
projection only:
unknown capability safety:


## Commands

delivery semantic:
deduplication:
command reuse conflict:
crash recovery:
runtime operation reconciliation:
exactly-once claimed:

Expected:

delivery = at-least-once
exactly-once claimed = false


## Events

runtime event support:
middleware observer support:
event source labeling:
duplicate handling:
sequence handling:
gap recovery:
snapshot authority:


## Production Effect

verified unchanged:
commit verified:
rollback verified:
pending verification:
unknown safety behavior:


## Writeback Boundary

runtime-defined boundary:
middleware invented command:
direct production mutation:

Expected:

middleware invented command = false
direct production mutation = false


## Multi-Task Chapter

active task authority:
selected task:
ambiguity handling:
historical task command safety:


## Developer Mode

explicit opt-in:
raw artifact protection:
raw prompt protection:
filesystem protection:
force transition exposed:
force writeback exposed:


## Tests

middleware:
runtime:
revision:
approval:
writeback:
events:
isolation:
full regression:


## Production Safety

canon:
history:
outline:
character state:
world state:
registry:
index:

Expected:

NO CHANGES


## Remaining Gaps

Only list real gaps discovered from current Core.

Do not invent future requirements.

==================================================
53. PASS Definition
==================================================

Foundation PASS 需要同时满足：

1. Core Contract Discovery 完成。
2. Middleware 没有发明 Runtime 不存在的生命周期。
3. Capability 来源于 Runtime/Core authority。
4. Middleware 不维护 transition legality matrix。
5. Bookshelf 不遍历打开所有 story DB。
6. Scope Guard 可以验证 story/timeline/task/artifact ownership。
7. Chapter 支持 active task 与 selected historical task 区分。
8. Snapshot Token 来源于 Runtime/Core authority。
9. Snapshot Token 不替代 SHA / Approval / CAS。
10. Revision authorization 保持 exact artifact binding。
11. Approval 保持 exact artifact binding。
12. Writeback boundary 完全服从现有 Runtime contract。
13. Production safety message 只来自 Verification evidence。
14. command_id 只提供 deduplication，不宣称 exactly-once。
15. Event 只是 notification。
16. Snapshot 仍是 authority。
17. Developer Mode 不能绕过 Runtime / Validator / Writeback。
18. GUI Contracts 有 schema compatibility policy。
19. Production NO CHANGES。
20. 所需 deterministic regression PASS。

==================================================
54. Stop Conditions
==================================================

遇到以下情况停止并报告：

- Runtime 无法提供 current active task authority
- Capability 只能靠 Middleware 复制状态机推导
- Writeback 实际边界与当前设计假设明显不同
- Verification 无法证明 Production effect
- Snapshot identity 无法安全构造
- 实现需要修改 Runtime semantics
- 实现需要增加第二套 Approval
- 实现需要增加第二套 Writeback authorization
- Production manifest 发生变化
- Story isolation 被破坏

不要为了完成 Middleware Foundation 强行解决。

==================================================
55. Final Principle
==================================================

The GUI should understand novels.

The Middleware should understand how to present the Core.

The Runtime should remain the only lifecycle authority.

The Validator should remain the artifact authority.

Exact approval should remain the user authorization authority.

Verification should remain the production-effect authority.

Canonical Writeback should remain the only production mutation path.

Do not move these authorities into the Middleware.