# Project Lifecycle Service + Middleware v0.1 Acceptance

## Result

PASS

## Skill Usage

codebase-recon: 已执行；仓库历史仅 3 个 commit，历史热点证据不足，因此以当前机器合同、实现和测试为主。  
brooks-lint: 使用仓库可用的 `brooks-review`（报告名 Brooks-Lint PR Review）；最终 100/100。  
gh-fix-ci: N/A；没有 GitHub Actions 失败请求或真实 CI 上下文。  
gh-address-comments: N/A；没有 PR review comment 上下文。

## Core Discovery

create_story: 复用现有 `scaffold.create_story()`，只增加原子 YAML 写和可选 checkpoint hook。  
story layout: 保持既有目录结构。  
initial timeline: story-local `registry/timelines.yaml`，默认 `main`。  
registry: Scaffold 保留全局和 story registry 写权威。  
index initialization: 使用现有 isolated atomic rebuild 创建空的有效 story DB。  
rollback: 原 Core 无；Service 对 receipt-owned、未注册部分 scope 做安全恢复。  
retry: 原 Core 不安全；Service 现在基于 receipt、marker、Registry 和 index evidence reconcile。  
bookshelf discovery: 仍读全局 catalog，并叠加 initialization projection。

## Architecture

Project Lifecycle Service: `novel_rag/project_lifecycle.py`。  
Project Middleware: `novel_rag/project_middleware/`。  
Middleware owns lifecycle: false。  
Scaffold replaced: false。  
Registry authority duplicated: false。  
Index authority duplicated: false。

## Lifecycle

create_project: 已实现、确定性、GUI-safe。  
initialization receipt: durable YAML receipt，绑定 command/request hash。  
INITIALIZING: 有明确 current step 和事件。  
FAILED: `INITIALIZATION_FAILED` 带结构化 code/recoverable。  
VERIFYING: 对 Registry/Timeline/Layout/Index/queries 做证据验证。  
READY: 仅全部 verification 为 true 后进入。  
retry: 检查现状并恢复，不创建第二个逻辑项目。

## Idempotency

same command same payload: 返回相同 initialization identity/READY receipt。  
same command different payload: `COMMAND_ID_REUSE_CONFLICT`。  
existing story collision: `PROJECT_ALREADY_EXISTS`，不覆盖、不合并、不接管。

## Scope

story: caller-provided logical ID，Foundation 不引入 slug 派生语义。  
timeline: 初始 timeline 必须安全并归属当前 story。  
reserved IDs: shared/global/Windows reserved/path-like/超长 ID 均拒绝。  
cross-story isolation: 只创建新 story scope 和其 index；shared/other story index 不变。

## Transaction / Recovery

preflight: normalized request、ID、碰撞在 durable mutation 前检查。  
journal/receipt: 每步原子保存 receipt/event。  
partial failure: atomic Registry write；receipt-owned marker 证明可清理范围。  
retry: OS advisory initialization/story locks、evidence reconciliation、损坏 story index 重建。  
false READY prevented: layout/timeline/registry/index/verification 各边界故障注入均保持 FAILED。

## Verification

story registered: verified。  
timeline valid: verified。  
timeline ownership: verified。  
layout valid: verified。  
index valid: SQLite schema read-only verified。  
project query: verified from catalog + story registry evidence。  
bookshelf behavior: READY 可打开；失败项目显式状态且 `ready_to_open=false`。

## Middleware

commands: create/retry delegate Lifecycle Service。  
queries: get initialization read-only。  
capability projection: retry only for recoverable FAILED receipt。  
raw path exposure: none。  
direct Core orchestration: none。

## API

create route: `POST /api/projects`。  
status route: `GET /api/project-initializations/{id}`。  
retry route: `POST /api/project-initializations/{id}/retry`。  
structured errors: invalid request、duplicate conflict、existing story、failure receipt 均有稳定 code。

## Tests

focused: 60 passed（最终 lock hardening 与 GUI-safe error contract 后）。  
scaffold: atomic writes、legacy behavior retained。  
registry: creation/collision/failure/retry covered。  
timeline: valid/invalid/reserved/ownership covered。  
index: empty valid DB、failure、corruption recovery、other indexes unchanged。  
isolation: shared/existing story index hash unchanged，Production aggregate unchanged。  
middleware: delegation、bookshelf status、read-only query covered。  
API: create/status/retry/duplicate/conflict/invalid schema covered。  
full regression: 441 passed，完整 55 个 `tests/test_*.py` 文件以四个互斥 basetemp 分区执行（121 + 102 + 130 + 88）。

## Brooks-Lint

score: 100/100。  
findings: 0 open；审查中发现的并发所有权/崩溃锁风险已修复并回归。  
remaining warnings: none。

## Production Safety

existing Canon: unchanged。  
existing History: unchanged。  
existing Outline: unchanged。  
existing Character State: unchanged。  
existing World State: unchanged。  
existing story indexes: unchanged。  
shared index: unchanged。

Expected:

NO UNEXPECTED CHANGES

Before/after 三个 aggregate SHA-256 完全一致，见仓库根目录两份 manifest。

## Remaining Gaps

v0.1 无阻断缺口。可选的后续优化是把同步 in-process create 执行放到后台 worker；这不改变当前 receipt/lifecycle 合同，也不属于本 workflow 的 Foundation 验收范围。
