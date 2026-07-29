# Brooks-Lint Review

**Mode:** PR Review  
**Scope:** Novel Knowledge Foundation 新增模块、Reference Core 变更与 `tests/test_knowledge_foundation.py`（大于 500 行，按最高风险路径审查）  
**Health Score:** 60/100  
**Trend:** First run — no trend data

整体权限边界与测试方向正确，但发布恢复和验证证据仍有两处会影响生产安全的缺口，修复前不能进入全量回归。

---

## Findings

### 🔴 Critical

**R6 — Verification 字段没有证明它声称的检索行为 [guided]**  
Symptom: `verify_publish` 将 SQLite 中存在 deprecated 行的数量写入 `deprecated_retrieved`，并把 draft/unapproved/quarantine 结果硬编码为零；这不是默认检索实际返回结果的证据。  
Source: Domain-Driven Design — Ubiquitous Language；Code Complete — Defensive Programming  
Consequence: GUI 可能显示“已安全验证”，实际报告只证明了表中行状态，无法证明默认查询排除了 deprecated/draft/proposal。  
Remedy: 在 `novel_rag/knowledge/transaction.py::verify_publish` 中基于真实默认查询和索引 source/status 生成这些字段，并让 status 依赖全部证据；原因是安全状态必须由实际观察而非默认值产生。

**R2 — Commit 后验证异常缺少统一回滚/恢复路径 [guided]**  
Symptom: `KnowledgeService.approve_knowledge_publish` 只在 verification 返回 failed 时回滚；若 SQLite/IO 验证直接抛异常，已提交事务可能保留且命令 receipt 尚未完成。  
Source: The Pragmatic Programmer — Orthogonality；Software Engineering at Google — Hyrum's Law  
Consequence: 网络重试或进程中断后，服务可能处于 `PUBLISHING/VERIFYING`，客户端重试却被状态机拒绝，形成 unknown commit state。  
Remedy: 在 `novel_rag/knowledge/service.py::approve_knowledge_publish` 抽取可恢复的 publish/verify helper；变更前先持久化 command request，所有验证异常均依据 journal 回滚或对已提交事务继续验证；原因是命令幂等必须覆盖“已接受但响应丢失”。

### 🟡 Warning

**R6 — Shared import 是声明存在但不可达的领域能力 [quick-fix]**  
Symptom: Scope Guard 支持带 capability 的 shared scope，但 `PUBLISHABLE_TYPES` 仅含 reference/canon，而 shared 又拒绝这两种类型。  
Source: Domain-Driven Design — Ubiquitous Language  
Consequence: 合同和实现语义分裂；任何授权共享导入都会在 proposal validation 阶段失败。  
Remedy: 在 `novel_rag/knowledge/planner.py` 允许已由现有 Core 正式支持的 rule/judgment/generator/audit/style 类型，并继续用现有 schema validator 阻止无效正文；原因是权限和可发布类型必须形成可达路径。

**R3 — Core 与 Middleware 各自定义 lifecycle event identity [quick-fix]**  
Symptom: `novel_rag/knowledge/events.py` 与 `novel_rag/knowledge_middleware/events.py` 都计算 Knowledge lifecycle event ID。  
Source: The Pragmatic Programmer — DRY；A Philosophy of Software Design — Information Leakage  
Consequence: 两套 event identity 规则会随字段演进漂移，Middleware 可能产生不同于 Core 的“同一事件”。  
Remedy: 删除 Middleware 的事件生成权，仅转呈 Core event；原因是 lifecycle event identity 属于 Knowledge Service authority。

---

## Summary

优先修复 commit 后恢复与真实 verification 证据，其次打通 shared 类型并移除重复事件权威。现有故障注入、exact hash、路径安全和 scope 隔离测试提供了良好修复基础。

## Fix Summary

| Finding | Tier | Target File | Action |
|---|---|---|---|
| R6 — Verification 证据 | guided | `novel_rag/knowledge/transaction.py` | 真实执行默认检索/排除检查 |
| R2 — Commit 后恢复 | guided | `novel_rag/knowledge/service.py` | 持久化 pending command 并统一恢复 |
| R6 — Shared 不可达 | quick-fix | `novel_rag/knowledge/planner.py` | 开放现有正式 system types |
| R3 — Event duplication | quick-fix | `novel_rag/knowledge_middleware/events.py` | 移除 Middleware event identity |

## Remediation Recheck

After the four scoped remedies and 27 focused tests, the recheck found no
remaining Critical, Warning, or Suggestion findings in the Knowledge change
scope. Core owns lifecycle/event identity, shared system imports are reachable,
verification fields derive from observations, and committed response-loss paths
reconcile through the persisted command request and transaction journal.

**Post-fix Health Score:** 100/100
