# Runtime Orchestrator Foundation

## Status

PASS

## Runtime

- task schema: `runtime-task-v1.0`，identity 固定包含 `story_id + timeline_id + task_id`。
- state machine: 显式 `RuntimeState` 与单点 `SUCCESS_TRANSITIONS`；禁止跨 stage 跳转。
- stage registry: Ruler、Judgment、Skeleton、Rendering、Audit、Revision Plan 均注册 input/output、executor、validator、retry/resume policy 与安全权限。
- artifact registry: path、SHA-256、stage、task identity 四重绑定；只复用正式 validator 通过的 artifact。
- transaction: immutable attempt/artifact → validator → hash → registry → checkpoint → task manifest 最后原子提交。
- lock: 本机 O_EXCL task lock，记录 owner/pid/host/time，支持 stale detection；Windows 使用只读进程句柄探测。

## Resume

- checkpoint: 6 个 validated checkpoints；最终 checkpoint 为 `REVISION_PLAN_VALIDATED`，全部 artifact hash 复核通过。
- resume cases: `PLAN_VALIDATED`、`SKELETON_VALIDATED`、`RENDERING_VALIDATED`、`AUDIT_REPORT_VALIDATED` 均有 deterministic 回归。
- crash recovery: 已覆盖模型返回后、artifact 写入后、validator 前、validator 后、checkpoint 前、state commit 前六个窗口。
- terminal no-op: 实际 CLI resume 返回 `already_at_terminal_boundary: true`、`model_calls: 0`、`files_modified: false`；provider calls 与 task 文件树均不变。

## Retry

- attempt model: attempt 永不覆盖；真实 Judgment attempt-01 失败证据保留，attempt-02 独立通过。
- dependency validation: retry 前重新验证 checkpoint identity/hash；上游变化返回 `RUNTIME_RETRY_DEPENDENCY_CHANGED`。
- repair accounting: Skeleton coverage repair 有独立 request/response 证据，task counter 为 1；最终修复已增加回归测试。

## Safety

- runtime indexed: false；fixture shared/story DB 均为 0 runtime documents。
- production writes: false；Reviser、Revision execution、Writeback 均未执行。
- manifest diff: NO CHANGES。
- production manifest: 785 entries。
- production digest: `32c494680b5a982a6bd80625feefc0a43ead92b7c49d467ced9febe219c6098c`。

## Tests

- unit: 296 passed（Audit 51 + Generator 80 + Runtime 43 + 其余基础 122）。
- Outline Foundation: PASS，10 scenarios，production protected trees unchanged。
- Planning Foundation: PASS（verifier exit 0；14 structural scenarios + CLI smoke；其旧 production-coordinate real-executor 项仍按设计报告 isolated blocker，由本次真实 Runtime E2E 覆盖真实链）。
- Generator Foundation: PASS，21 checks。
- Audit Foundation: PASS，23 checks。
- retrieval: 46/46 passed。
- isolation: PASS，cross-story leaks 0。
- workspace/backup guard: PASS，726/726 files，hash mismatches 0。

## Real E2E

- task_id: `runtime-real-01-task`
- run_id: `20260728-runtime-real-01`
- stages: Ruler → Judgment attempt-01 rejected → Judgment attempt-02 → Skeleton → Skeleton Coverage Repair → Rendering → Audit → Revision Plan。
- model calls: 7。
- terminal state: `STOP_BEFORE_REVISION`。
- audit report: validator-legal。
- revision plan: validator-legal。
- terminal resume model calls: 0。
- artifact count: 27。
- checkpoint count: 6。
- evidence: `tests/runtime/e2e-20260728-runtime-real-01/`。

## Out of Scope

- Reviser: not implemented。
- Re-Audit Loop: not implemented。
- Approval: not implemented。
- Writeback: not implemented。
- Production CLI story integration: not implemented。
- GUI / streaming / background queue / distributed workers: not implemented。

## Unresolved

None.
