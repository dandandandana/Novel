# 多小说隔离架构 v2

## 目标

系统保留可跨作品复用的规则、Judgment、Generator、Audit、文风审计与模板，但人物、前文、世界观、大纲、角色状态、世界状态和反馈必须按小说物理隔离。隔离不能只依赖查询参数，也必须体现在目录和 SQLite 文件上。

## 三层结构

### 全局目录层

`registry/stories.yaml` 只登记小说，不存放任何单部小说的世界线、人物或版本关系。`registry/layout.yaml` 固定当前布局版本为 `2.0`。

### 共享系统层

`shared/` 只允许以下系统文档：

- `rule`
- `judgment_spec`
- `generator_spec`
- `audit_spec`
- `style_audit`

这些文档统一使用 `story_id: __shared__`、`timeline_id: global`。`shared/registry/module-defaults.yaml` 定义新小说默认继承的模块，`shared/registry/version-map.yaml` 只允许指向共享文档。

### 小说隔离层

每部小说位于 `stories/<story_id>/`，包含自己的：

- 正式设定、前文与大纲；
- 角色和世界当前状态、快照与变更记录；
- 用户反馈；
- 世界线、角色变体、别名、版本表和模块映射；
- 检索回归用例；
- 可选的 `system-overrides/`。

小说文档的 `metadata.story_id` 必须等于物理目录名。普通内容不得进入 `system-overrides`；小说专属系统文档不得混入 `canon`、`history` 等内容目录。

## 索引与查询边界

索引文件按物理范围拆分：

```text
index/shared.db
index/stories/<story_id>.db
```

一次普通查询只打开目标小说的数据库和 `shared.db`。实现没有“搜索所有小说后再过滤”的步骤，因此其他小说的人物、前文和世界观不会进入候选集。`--no-shared` 会只打开目标小说数据库。

## 四级 Outline MVP

正式大纲属于小说隔离层，统一采用 `document_type: outline`，按作用域分为：

- `series`：全书方向、长期终点、全局禁止结果与禁止提前揭示的信息；
- `volume`：单卷阶段目标、关键节点、结尾状态与交接；
- `chapter`：本章有序节点、必须结果与章节钩子；
- `scene`：作者已经明确决定的 POV、地点、参与者、信息增量和退出条件。

主世界线的规范路径为：

```text
stories/<story_id>/outline/series/<outline_id>.yaml
stories/<story_id>/outline/volumes/volume-<VV>.yaml
stories/<story_id>/outline/chapters/volume-<VV>/chapter-<CCC>.yaml
stories/<story_id>/outline/scenes/volume-<VV>/chapter-<CCC>/scene-<SSS>.yaml
```

非 `main` 世界线使用 `outline/timelines/<timeline_id>/` 下的同构目录，避免相同卷章坐标发生物理覆盖。路径只能由 `novel_rag.layout.outline_document_path` 生成；所有写入在规范化绝对路径后必须仍位于 `D:\Novel` 和目标小说 Outline 根目录内。

Outline 元数据除通用字段外，必须包含 `outline_level`、`outline_id`、`document_key` 和 `source_hash`。level 与 `volume/chapter/scene` 坐标组合受到严格校验。同一作品、世界线、层级和坐标最多有一个 active 文档；draft、deprecated 和 archived 默认不进入 Outline Stack。

Outline 文档进入当前作品的 SQLite 索引。结构化 summary、约束和 node 分别切块，每块保留 `document_key`、`constraint_id/node_id` 与完整坐标。Stack 查询使用 SQLite 元数据精确过滤，固定按 `series → volume → chapter → scene` 排列，不通过相似度猜测卷章，也不打开其他作品数据库。

`resolved_outline_contract`、`generation_plan`、骨架稿和审计报告都是 runtime 产物，不属于持久化 Outline，默认不索引。Resolver 仅从当前 Stack 编译合同，保留每条约束的 `source_trace`；上级禁止项持续继承，只有带原因和明确 target 的 override 才能替换或移除约束。hard conflict 会阻止成功 resolve。

导入顺序为 `parse → normalize → validate all → plan → dry-run/事务写入 → 当前故事索引 → 精确检索验证`。同 key、同 hash 返回 unchanged；内容变化必须显式 `--replace` 或 `--new-version`，旧文档进入相邻 `deprecated/` 目录并由 `supersedes` 与本作 version-map 保持追溯。文件、version-map 与故事数据库作为同一事务回滚。

## 生成前 Planning Pipeline

章节生成前的唯一顺序为：

```text
Planning Request
→ exact Outline Stack
→ resolved_outline_contract
→ Ruler
→ execution_contract validation
→ writing_context
→ Judgment
→ raw response preservation
→ safe canonicalization
→ strict generation_plan validation
→ optional one-shot constrained repair
→ generation_plan validation
→ STOP_BEFORE_GENERATOR
```

Ruler 只接收 resolver 编译后的 `resolved_outline_contract`，不会重新读取四级 Outline 原文。章节级请求必须真实命中 `series + volume + chapter`；`scene` 可以缺失，此时 Judgment 只在 runtime 中动态拆场，不回写 `outline/scenes/`。Ruler 和 Judgment 的 active 版本由目标作品及世界线的 `module-map.yaml` 精确选择，deprecated、其他作品和其他世界线不能进入输入。

模型/Agent 传输通过 `PlanningStageExecutor` 边界注入。生产 CLI 不提供 fake 后端，也不会在真实 executor 缺失时伪造成功；测试中的确定性 executor 仅用于验证协议、阶段顺序、错误路径和持久化边界。Ruler 与 Judgment 输出均经过独立结构校验。Judgment 使用 `generation-plan-v1.1` 单一合同：只允许对 list coverage wrapper、显式历史别名和由当前 chapter node IDs 推导的计数做无损 canonicalization；`complete` 不会被猜测为合法 disposition，未知字段不会被静默删除。正式 validator 始终是唯一 gate。

第一次 Judgment validation 仅在错误被标记为可修复时，允许一次 `judgment_output_repair`。repair 只能修改报错路径，且必须通过 chapter core、场景/节点顺序、node 7 信息释放、node 8 优先级、merge/compress、相对权重、保护项与 forbidden reveal 的确定性不变量比较；失败或语义漂移立即 `STOP_BEFORE_GENERATOR`。每次真实响应先原样保存到 `runtime/attempts/<task_id>/judgment/`，并分别保存 parsed、canonicalization、validation、repair request 与 invariant diff；只有最终通过 validator 的 canonical plan 才进入 `generation-plan.yaml`。

成功且显式要求写入时，十份结构化产物以 staging 目录原子替换到：

```text
stories/<story_id>/runtime/current-task/
```

旧的完整 current-task 会整体归档到 `runtime/completed/`。这些文件统一标记为 `runtime_artifact/status: runtime`，不进入正式资料索引。Planning 对 `history`、`character-state`、`world-state`、`canon`、`outline`、`registry`、目标故事数据库和共享数据库建立前后 SHA-256 manifest；任一差异都以 `FORBIDDEN_PERSISTENT_WRITE` 终止。

## Generator Spec Foundation

Generator 只消费已经通过 Planning 门禁的 `execution_contract`、`generation_plan` 与 `writing_context`，不重新读取原始 Outline，不重新判断 S/A/B/C，也不承担 Audit、Revision 或正式回写。跨作品长期规范位于：

```text
shared/generator/
├── manifest.yaml
├── active/global/
│   ├── generator-global-v1.0.yaml
│   ├── generator-skeleton-v1.0.yaml
│   ├── generator-rendering-v1.0.yaml
│   ├── generator-dialogue-v1.0.yaml
│   ├── generator-action-v1.0.yaml
│   ├── generator-emotion-v1.0.yaml
│   └── generator-exposition-v1.0.yaml
└── deprecated/
```

作品、世界线、任务或场景专属覆盖只能放在 `stories/<story_id>/system-overrides/generator/`，并由该作 `registry/module-map.yaml` 显式选择。selector 先按 module map 锁定 active 版本，再按 story/timeline/task/scene 精确筛选；deprecated 不参与，同优先级 mandatory 冲突直接停止。所选 Spec 必须已经存在于目标故事索引或 `shared.db`，不使用相似度猜测模块。

唯一模型输入为 `generator_input`：

```text
validated execution_contract
+ validated generation_plan
+ writing_context
+ selected Generator Specs
+ mandatory Style Audit
+ optional approved samples
```

输入保留 Planning task、合同、计划、模块版本与来源 provenance，并明确声明没有原始 Outline 和整部 History。Generator 在执行前重新运行 Planning validators；identity、Planning 状态、blocking unknown、hash 或 provenance 任一不一致都会失败。

执行被强制拆成两个 provider-neutral stage：

```text
generator_skeleton
→ skeleton coverage / budget / fact validation
→ generator_rendering
→ rendering inheritance / authorization validation
→ STOP_BEFORE_AUDIT
```

Skeleton 负责完整因果骨架、节点顺序、合并关系和低修辞表达；Rendering 只能在已通过 Skeleton 上强化 S 与 Judgment 明确授权的 A。两阶段都必须输出逐 plan node coverage、精确正文 span、实际长度、预算、授权和来源追踪。validator 会检查 B 膨胀、C 回流、merge 拆分、未授权 A、平均用力、forbidden reveal、事实变化、重大新增设定/关系/象征/回忆及工作流文本暴露。

Generator 复用 `stories/<story_id>/runtime/current-task/`，以相邻 staging 目录原子扩展 Planning 的十个产物。新增文件为：

```text
generator-input.yaml
generator-module-selection.yaml
skeleton-draft.md
rendered-draft.md
draft-coverage.yaml
skeleton-validation.yaml
rendering-validation.yaml
generator-stage.yaml
```

这些产物统一标记为 runtime，正文 Markdown 带机器可读 `draft_metadata` envelope；它们不进入文档加载器或 SQLite 索引。Skeleton 失败不会运行 Rendering，Rendering 失败不会覆盖已通过的 Skeleton runtime。Generator 对正式故事目录和两个索引建立前后 manifest，任何 executor 越权写入都以 `GENERATOR_PERSISTENT_WRITE` 终止。

生产 CLI 不提供 fake backend；`GeneratorStageExecutor` 只定义 `generator_skeleton` 与 `generator_rendering` 的中立边界。测试用确定性 executor 只能证明模块选择、结构协议、validator、停止和持久化边界，不能证明真实文学语义。真实 executor 未配置时，生产运行必须结构化失败，不得伪造正文或成功状态。

### Generator Draft Coverage Contract v1.0

Generator 的模型边界采用“正文与 coverage 同一结构化响应、运行时分离保存”的协议。权威合同只有一份，位于 `novel_rag.generator_coverage`；`generator-draft-coverage-v1.0` 的 schema、prompt 字段、canonicalizer 和 validator 都由该模块导出，active Generator Spec 只声明阶段职责，不复制第二份字段表。`generator_input.draft_coverage_contract` 保存本次计划节点、合法 enum、预算和 schema 快照，真实 prompt 由代码按它生成。

两阶段响应均包含：

```text
stage_output
├── draft_metadata
├── content
├── draft_coverage
├── declarations
└── factual_events
```

`draft_coverage.nodes` 按 `generation_plan.scenes[].nodes[].node_id` 原序逐一对应。span 使用 Python 字符偏移：零起点、右端不含；一个节点可有多个不重叠 span。merge 节点用 `status: merged + merge_with` 表示，并与目标共享相同 span；`merge_with` 必须保持规划中的原始形状（当前规划为字符串列表，兼容旧标量/null）。compressed 节点使用短 span；C 节点只能 `omitted/forbidden` 且没有 span。`actual_size` 是各 span 的 `end-start` 之和。Skeleton 与 Rendering 共用此 schema；Rendering 的 `inherited_from_skeleton` 是完整已验证 Skeleton coverage 的稳定 JSON 哈希，该精确值由合同提供，并保持节点身份、importance、treatment、merge、authorization 和 disposition 不变。

merge/compress 预算由 `generator_coverage.effective_node_budget` 单一计算：`compression_ratio=0.85`，`effective_max_chars=floor(planned_chars × compression_ratio)`。`planned_chars`、`compression_ratio`、`effective_max_chars` 同时进入 generation/runtime coverage budget；Prompt 逐节点给出实际整数上限，Validator 调用同一函数，不另存一份阈值。

模型响应首先原样保存，然后依次执行：

```text
raw response
→ parse draft / coverage
→ safe canonicalization
→ strict structural coverage validation
→ optional one-shot coverage-only repair
→ semantic/budget/information validation
→ validated stage artifact
```

canonicalizer 只处理显式历史别名、单 span 转 list、空 list、计数和由已验证 runtime 注入的 identity/hash；未知字段保留并由 validator 报错。它不从正文关键词猜节点、不补造缺失节点、不重排、不改 importance/treatment/merge，也不修改正文或 generation plan，并满足输出幂等。

每个阶段最多一次 coverage-only repair。repair 输入包含不可变正文及 hash、原始与 canonical coverage、完整结构化错误、generation plan 和权威合同；输出只能有 `draft_coverage`。正文 hash、计划、节点顺序、7/8 节点、merge/compress、forbidden reveal 和全部非 coverage 字段均是不变量。若 required node 实际未写入正文，repair 必须保留 `missing_in_draft`，门禁失败并停止，不得伪造 covered。

真实调用证据保存在：

```text
stories/<story_id>/runtime/attempts/<task_id>/generator/
```

attempt 01 的 raw response、parsed output、draft、raw coverage、canonicalization 和 validation 永不被 repair 覆盖；attempt 02 单独保存 repair request/response/coverage/validation。最终 coverage 的 `draft_hash` 必须与 attempt 01 正文一致。这里只保留最终结构化响应，不保存隐藏推理或凭证。

Rendering gate 必须同时满足 Skeleton 正文有效、coverage 有效、draft hash 匹配、generation plan 有效和零未解决 coverage 错误。任何一项失败即 `STOP_BEFORE_RENDERING`；Rendering 不得顺便修复 Skeleton。Rendering coverage 失败也只允许一次 coverage-only repair，失败则 Audit 不运行。

coverage validation 明确区分 `structural` 与 `semantic`：ID、enum、span、hash、budget 和 merge 可由静态 validator 确认；required effect、信息释放和关系过程的真实语义继续由 Generator semantic checks 与真实 Audit 判断。结构 coverage 通过不等于正文质量通过。

## Audit Spec Foundation

Audit 只消费已经通过 Generator 门禁并停在 `STOP_BEFORE_AUDIT` 的 runtime，不重新生成正文、不修改 Planning 合同或计划，也不直接执行修订。跨作品协议位于：

```text
shared/audit/
├── manifest.yaml
├── active/
│   ├── global/
│   │   ├── audit-master-v1.0.yaml
│   │   ├── audit-ruler-compliance-v1.0.yaml
│   │   ├── audit-outline-canon-v1.0.yaml
│   │   ├── audit-continuity-v1.0.yaml
│   │   ├── audit-character-v1.0.yaml
│   │   ├── audit-judgment-execution-v1.0.yaml
│   │   ├── audit-structure-v1.0.yaml
│   │   ├── audit-style-v1.0.yaml
│   │   └── audit-wording-v1.0.yaml
│   ├── task-specific/
│   └── scene-specific/
└── deprecated/
```

selector 复用 module map 和隔离索引，按 story、timeline、task、scene、scope、priority 与 enforcement 精确选择。章节专项覆盖不得削弱 Ruler、大纲/Canon、连续性、人物和 Judgment 执行等事实层 mandatory checks；同级 mandatory 冲突直接停止。Style Audit 只进入文风和句词层的判断依据。

唯一输入 `audit_input` 绑定 Planning task、Generator input、Skeleton、Rendering、coverage、两阶段 validation、resolved Outline、最小 Canon/History/State、active Audit Specs、active Style Audit 及 provenance。Input validator 重新验证 identity、Generator 输出与 Skeleton 继承关系，拒绝其他作品/世界线、整部 History、原始 Outline 和任何正式资料写入目标。

报告固定按以下顺序覆盖八个 mandatory dimensions：

```text
ruler_compliance → outline_canon → continuity → character
→ judgment_execution → structure → style → wording
```

每项 issue 必须包含 severity、check mode、draft/source/plan/contract 至少一种证据、source trace、修订范围、依赖和合法 fallback。`critical` 与 `major` 阻止 release 且不得自动修；`cosmetic` 不能触发 Ruler、Judgment 或整章 Generator 重跑。Revision Plan 只描述事实结构优先、文风句词在后的修订动作，默认最多三轮，不执行正文修改。

Audit 以单次非流式 executor stage `audit` 运行。测试 fake 只能通过依赖注入证明结构协议；生产 CLI 不暴露 fake，也不把静态检查冒充语义审计。未配置真实 executor 时明确报告真实语义 Audit 阻塞。

成功结构校验后，Audit 原子扩展当前 task runtime：

```text
audit-input.yaml
audit-module-selection.yaml
audit-report.yaml
revision-plan.yaml
audit-stage.yaml
```

通过和阻断报告都可以保留，但阻断报告只能标记 `release_blocked`。阶段始终以 `revision_executed: false`、`STOP_BEFORE_REVISION` 停止，不覆盖 `rendered-draft.md`，不索引 runtime，也不写 History、State、Outline、Canon 或数据库。

## Runtime Orchestrator Foundation

Core Pipeline 与 Runtime Orchestrator 是两层职责：Pipeline 决定一个 stage 做什么，并由各模块的正式 validator 决定产物是否合法；Runtime 只决定何时调用 stage、保存哪些产物、下一步是否合法、失败后在哪里停止以及从哪个 checkpoint 恢复。Runtime 不复制 Ruler、Judgment、Generator 或 Audit 的业务 schema，也不参与小说语义判断。

统一链路为：

```text
Runtime Request → Task → Planning
→ Ruler → execution_contract validator
→ Judgment → generation_plan validator
→ Skeleton → coverage + skeleton validators
→ Rendering → coverage + rendering validators
→ Audit → audit_report validator
→ Revision Plan validator
→ STOP_BEFORE_REVISION
```

显式状态定义在 `novel_rag.runtime.RuntimeState`，合法边由 `SUCCESS_TRANSITIONS` 单点注册。任何 validated 状态都必须携带对应正式 validator 的 PASS 结果；Runtime 不允许跨阶段跳转。生成阶段先停在 `STOP_BEFORE_REVISION`；显式授权后可进入一次 Reviser/Re-Audit，并停在 `AWAITING_USER_APPROVAL`。只有绑定 exact revised-draft artifact SHA-256 的正式 approval 才能继续，经 `USER_APPROVED → WRITEBACK_PREPARING → WRITEBACK_PREPARED → WRITEBACK_VALIDATING → WRITEBACK_VALIDATED → WRITEBACK_COMMITTING → WRITEBACK_COMMITTED` 到达生产成功终态。

Runtime task 位于现有故事 runtime 内，不建立第二套资料库：

```text
stories/<story_id>/runtime/
├── current-task/                 # 兼容现有已验证 Pipeline layout
└── tasks/<task_id>/              # 统一事务 task
    ├── task.yaml                 # 唯一 commit pointer / 权威 manifest
    ├── artifacts.yaml            # 由 manifest 派生，可恢复
    ├── lock.yaml
    ├── cancel-request.yaml
    ├── checkpoints/
    ├── attempts/<stage>/attempt-NN/
    ├── artifacts/<stage>/attempt-NN/
    ├── logs/
    └── errors/
```

Artifact identity 绑定 `relative path + sha256 + stage + 完整 task identity`；完整 identity 至少含 `story_id + timeline_id + task_id`。文件存在不等于可复用。只有正式 validator 通过的 artifact 才能进入 checkpoint；resume 会重新验证 identity、hash、validator result 和上游依赖。Retry 只运行当前 FAILED stage，创建新 attempt，且上游 hash 改变时返回 `RUNTIME_RETRY_DEPENDENCY_CHANGED`。

`task.yaml` 是事务的最终 commit pointer。stage 输出先写不可变 attempt/artifact 文件并 fsync，再验证、计算 hash、写 checkpoint 和派生 registry，最后原子替换 manifest。崩溃时未被 manifest 引用的临时或半成品不会成为 validated state；恢复以最后合法 checkpoint 为准。每个 task 使用本机 O_EXCL 锁，记录 owner、pid、host 与 acquired time；Windows 通过只读进程句柄判断 stale lock，不使用可能终止进程的 `os.kill(pid, 0)`。

正常阶段与 commit 完成后均设置：

```yaml
safety:
  production_write_allowed: false
  runtime_index_allowed: false
```

只有 `WRITEBACK_VALIDATED → WRITEBACK_COMMITTING` 的事务窗口会发放 scoped production capability；它同时绑定 `transaction_id`、精确 target 列表和 expected-before hashes，commit 或 rollback 后立即失效。该权限不是全局开关。

Runtime path 不属于可索引文档目录。stage 前后继续复用现有 production snapshot guard，任何 History、Character State、World State、Outline、Canon、feedback 或隔离索引变化都会失败。Inspect/List 是纯只读；cleanup 默认 dry-run，且不会删除 validated checkpoint、raw response 或最终 task manifest。

## 新建小说

```powershell
novel-rag create-story <story_id> --title "作品名"
```

该命令会创建完整隔离目录、主世界线注册、空人物/别名/版本表、检索测试文件和系统覆盖目录，并复制共享模块引用到本小说的 `module-map.yaml`。随后将资料写入新目录，执行 `validate`、`index` 和检索测试。

## 系统级更新

更新共享规则或文风时：

1. 在 `shared/<module>/` 创建新版本并废弃旧版本；
2. 更新 `shared/registry/version-map.yaml`；
3. 更新 `shared/registry/module-defaults.yaml`；
4. 对需要采用新版本的各小说更新其 `registry/module-map.yaml`；
5. 为受影响小说增加检索用例；
6. 全量校验并重建所有隔离索引。

## 单部小说回写

先将 `STORY_ROOT` 解析为 `stories/<story_id>`，随后所有设定、正文、状态、版本表和检索用例都只能在该根目录内修改。根 `registry/stories.yaml` 只更新卷章坐标，不承载人物与剧情内容。

## 备份与恢复

迁移前快照位于：

`backups/pre-multi-story-isolation-20260718-204215/`

`BACKUP-MANIFEST.json` 记录 726 个文件的相对路径、字节数和 SHA-256。迁移脚本在改动资料前逐文件验证清单。

如需恢复旧版，先停止任何写入，再将当前工作目录另行备份，然后把快照中的 `novel-rag/`、`novel_rag/`、`scripts/`、`tests/`、`README.md` 和 `pyproject.toml` 复制回 `D:\Novel`。这是覆盖式恢复，执行前必须再次确认目标目录。迁移记录保存在 `registry/migration-v2.yaml`，旧的混合索引仅归档在 `archive/legacy-index/`，运行时不会读取。

## 强制不变量

- 根目录不得重新出现旧版 `canon/`、`history/`、`rules/` 等平铺库。
- 未登记在 `registry/stories.yaml` 的小说目录无效。
- 共享版本表不得指向小说文档，小说版本表不得指向其他范围文档。
- 模块映射只能指向本小说系统覆盖或共享系统文档。
- `document_id` 在当前加载范围内必须唯一。
- 任一校验错误都会阻止索引更新。
- Runtime approval、state delta、writeback plan/preview/journal/verification/report 永不进入 production index。
- Canonical writeback 必须 index-last；任何 required operation 失败都按 journal 逆序恢复并验证 before manifest。
