# Shared Upload Intake Foundation v0.1 Acceptance

## Result

PASS

## Baseline

- initial full regression: 前一已完成 Runtime/Project Lifecycle 工作树基线为 441 passed；本目标实现前的 Knowledge probe 为 26 passed、1 个旧 quarantine 物理路径断言待兼容更新。
- initial working tree: 19 个 tracked 修改和既有 Author Draft Producer / Project Lifecycle untracked 成果已清点。
- Author Draft Producer preserved: 是；相关 Runtime、Draft、GUI Editor、测试与文档均仍存在。

## Skill Usage

- codebase-recon: 已执行。仓库仅 3 个 commits，历史证据较浅，因此 Python contracts、validators、tests 与当前目录边界作为主要权威。
- brooks-lint: 已执行并完成 remediation 后复审，100/100。
- gh-fix-ci: 未使用；没有 GitHub Actions 故障任务。
- gh-address-comments: 未使用；没有 PR review comment 任务。

## Discovery

- existing Knowledge upload: `KnowledgeService.create_upload` 原先直接拥有文件 receipt/quarantine。
- existing quarantine: story/shared 各自的 `runtime/knowledge-imports`。
- existing UploadReceipt: Knowledge-specific staged snapshot receipt。
- hash policy: 保留 raw uploaded bytes SHA-256。
- scope validation: 复用 Registry story/timeline ownership，并兼容 Project Lifecycle readiness；没有 receipt 的 legacy valid story 仍可用。
- path safety: 在 Shared Intake 统一覆盖 traversal、absolute/drive/UNC、control、Windows device name 与 normalization。
- size policy: 复用 4 MiB 限制，64 KiB 分块接收。
- encoding policy: strict UTF-8；不重写字节。
- index exclusion: runtime quarantine 不由 formal document loader 或 Index Core 枚举。

## Architecture

- horizontal infrastructure: true
- import lifecycle authority: false
- semantic parsing: false；YAML safe parsing 仍由 Knowledge/未来 Outline 拥有。
- publication authority: false
- index authority: false

## Intake

- upload_id: 服务端 UUID identity。
- server-side SHA: 分块接收时按 raw bytes 计算。
- safe filename: NFC + allowlist + path/device/control 防护；物理对象路径仅由 command digest 生成。
- size limit: 4 MiB，可在 service construction 窄配置。
- immutable quarantine: completed content 只读、无 overwrite/edit API，修改必须创建新 upload。
- atomic completion: content fsync、receipt fsync、目录原子 rename 后才发布 RECEIVED journal。
- partial failure handling: stage 清理；无 RECEIVED receipt、正式文档、Index mutation 或 retrieval exposure。

## Scope

- story validation: PASS
- timeline ownership: PASS
- scope binding: receipt 永久绑定完整 logical scope。
- cross-story resolution: `UPLOAD_SCOPE_MISMATCH`。
- shared scope: 仅显式 `allow_shared`，Knowledge 通过既有 `knowledge:shared:publish` capability 启用。

## Intent

- outline_import: 支持；只绑定 routing intent，不解析 Outline。
- knowledge_import: 支持。
- cross-intent reuse: `UPLOAD_INTENT_MISMATCH`。

## Idempotency

- same command same content: reconcile 同一 upload identity/receipt。
- same command different content/request: `COMMAND_ID_REUSE_CONFLICT`，覆盖 bytes、scope、intent 和 metadata。
- concurrency: OS advisory command lock；相同并发 retry 只生成一个 authoritative object/receipt。

## Knowledge Compatibility

- create_upload delegation: `KnowledgeService` 委托 Shared Intake，并用 compatibility presenter 保留旧 snapshot 字段和错误码。
- Proposal semantics changed: false
- Planner semantics changed: false
- Publish semantics changed: false

## Exclusion

- formal loader: PASS
- story index: PASS
- shared index: PASS
- normal retrieval: PASS
- runtime/quarantine sentinel retrieved: false

## API

- multipart/bounded upload: `POST /api/uploads`，总 body 受 Intake limit + multipart overhead 限制，短读拒绝。
- safe response: 只返回 canonical receipt。
- raw path exposure: false
- raw traceback exposure: false

## Brooks-Lint

- score: 100/100
- findings: 0 remaining；审查中发现的长恢复方法已局部提取并复审。
- remaining: none

## Tests

- focused: 162 passed；remediation 后风险子集 88 passed。
- knowledge: PASS，包括旧 lifecycle、共享 scope、metadata conflict 与错误兼容。
- API: PASS，包括 multipart、幂等、冲突、scope、unsafe filename、oversize。
- loader: PASS
- index: PASS
- isolation: PASS
- full regression: 469 passed（121 + 116 + 132 + 100），无真实模型或 Production publish。

## Production Safety

- Canon: hash-identical
- History: hash-identical
- Outline: hash-identical
- Character State: hash-identical
- World State: hash-identical
- Registry: hash-identical
- story indexes: hash-identical
- shared index: hash-identical

Before/after 文件计数与 aggregate SHA-256 全部一致；受保护目录没有 Git working-tree mutation，`unexpected_mutations: []`。

## Working Tree Preservation

- Author Draft Producer changes: preserved
- unexpected removals: 0
- unrelated modifications: 0；本目标只重叠修改 GUI composition/API、Knowledge adapter、Project Lifecycle 的共享 lock 提取和相关测试/文档。

## Remaining Gaps

- generic `discard_upload` 与 cleanup daemon 暂缓；当前 incomplete stage 在请求失败时清理，已接收对象保持不可变证据。
- Outline Middleware 尚未接入；下一目标直接复用 receipt、scope/intent binding 与 `resolve_upload()`，并在下游新增 Outline-specific parsing/proposal/confirmation。
- 当前 upload lookup 通过 runtime command journal 线性扫描；Foundation 规模可接受，若 upload 量显著增长再引入非语义 identity index。

## PASS Definition

workflow2 的 25 项 PASS 条件全部满足：Shared Intake 保持横向、身份与 SHA 服务端生成、路径与 scope/intent 安全、部分失败不可消费、Knowledge 生命周期兼容、零 formal/index mutation、幂等并发稳定、API 不泄漏路径、Brooks-Lint/聚焦/完整回归通过、Production 未变且既有 Author Draft 工作树完整保留。
