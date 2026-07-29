# 章节确认与知识库更新工作流

以下所有相对路径均以目标小说的隔离根 `stories/<story_id>/` 为起点；不得把人物、正文或状态回写到 `novel-rag/` 根目录。

## 分层 Outline 工作流

四级持久化大纲使用 `series → volume → chapter → scene`。它们只描述作者确认的未来计划，不得据此提前更新 History、人物状态或世界状态。`resolved_outline_contract` 是每次按当前坐标临时编译的唯一运行时合同，与 Judgment 的 `generation_plan` 明确分离。

### 输入与解析

导入支持 YAML/YML、Markdown 和 TXT。YAML 可使用 `---` 保存多个独立文档。单层自然语言文件通过 CLI 提供 level 与坐标；编号 `1.` 到 `10.` 保持为完整有序节点，括号和长句不会按标点拆碎。未使用显式标签的自然语言节点默认只是 ordinary node，不会自动升级为硬约束。

一个 Markdown/TXT 文件可用以下边界保存多层大纲：

```text
:::outline
level: chapter
volume: 4
chapter: 18
title: 战后修正期
:::
1. 立香报告情况。
2. 众人决定休整。
:::end-outline
```

可选显式标签为 `[必须发生]`、`[建议发生]`、`[可选]`、`[禁止发生]`、`[必须揭示]`、`[禁止揭示]`、`[必须结果]` 和 `[结束状态]`。任何块失败时整批不落盘。

### 实际 CLI

```powershell
# 只读校验自然语言章节细纲
python -m novel_rag.cli outline validate .\outline.txt `
  --story-id overturned-world-fujimaru --timeline-id main `
  --level chapter --volume 4 --chapter 18

# dry-run：不创建目录、不修改 registry、索引或 mtime
python -m novel_rag.cli outline import .\outline.txt `
  --story-id overturned-world-fujimaru --timeline-id main `
  --level chapter --volume 4 --chapter 18 --dry-run

# 正式导入；同内容再次执行返回 unchanged
python -m novel_rag.cli outline import .\outline.txt `
  --story-id overturned-world-fujimaru --timeline-id main `
  --level chapter --volume 4 --chapter 18

# 内容变化必须明确更新意图
python -m novel_rag.cli outline import .\outline-v2.txt `
  --story-id overturned-world-fujimaru --timeline-id main `
  --level chapter --volume 4 --chapter 18 --replace

# 按坐标读取粗到细的 Stack
python -m novel_rag.cli outline stack `
  --story-id overturned-world-fujimaru --timeline-id main `
  --volume 4 --chapter 18 --scene 2

# 编译 runtime 合同；默认只输出 stdout
python -m novel_rag.cli outline resolve `
  --story-id overturned-world-fujimaru --timeline-id main `
  --volume 4 --chapter 18 --scene 2

# 只有显式 --output 才能写入本作 runtime
python -m novel_rag.cli outline resolve `
  --story-id overturned-world-fujimaru --timeline-id main `
  --volume 4 --chapter 18 --scene 2 `
  --output current-task/resolved-outline-contract.yaml
```

### Stack、继承与冲突

Stack 精确读取当前 active 的 series、当前 volume、当前 chapter 和当前 scene；缺少下层时返回部分 Stack，不从其他卷章猜测。Resolver 对累积字段去重并保留 source trace；`forbidden_reveals` 和 `must_not_happen` 不会因下层缺省消失。不同层级的普通目标可同时存在并逐级细化。标量状态按层级保存，不用场景结束状态覆盖全书结局。

显式 override 必须提供唯一的 `document_key + constraint_id`、operation、reason 和强度。普通 override 不能移除硬约束；hard override 会进入 `override_log`。同一事件同时 must/must-not、同坐标多个 active、override 目标缺失等 hard conflict 会令 resolve 返回非零退出码。

### 验证命令

```powershell
$env:TEMP = "D:\Novel\.outline-mvp-temp"
$env:TMP = $env:TEMP
python -m pytest -q
python scripts\run_retrieval_tests.py
python scripts\verify_multi_story_isolation.py
```

## Planning：Outline → Ruler → Judgment

Planning 只生成正文之前的执行合同与资源计划，不生成骨架稿或正文，也不运行 Generator/Audit。章节请求允许没有持久化 scene outline，但必须有当前作品、世界线和坐标精确匹配的 active `series`、`volume`、`chapter`。

### CLI

```powershell
# 只读：构造 task identity、Stack、resolved contract、检索计划、模块版本和 runtime 目标
python -m novel_rag.cli planning inspect `
  --story-id <story_id> --timeline-id main --volume 4 --chapter 18

# dry-run：与 inspect 等价地只构造输入计划；不调用 executor、不写 runtime、不改 DB
python -m novel_rag.cli planning run `
  --story-id <story_id> --timeline-id main --volume 4 --chapter 18 --dry-run

# 真实执行入口；当前仓库未配置真实 executor 时会结构化返回 RULER_EXECUTION_FAILED
python -m novel_rag.cli planning run `
  --story-id <story_id> --timeline-id main --volume 4 --chapter 18 `
  --target-length 8000 --write-runtime

# 只读校验已有 runtime，不重跑 Ruler/Judgment
python -m novel_rag.cli planning validate --story-id <story_id>
```

`planning run` 默认只输出摘要；`--stdout` 输出完整结构化结果；`--write-runtime` 才写 `runtime/current-task`。成功结果必须同时包含 `next_stage: generator`、`generator_executed: false` 和 `STOP_BEFORE_GENERATOR`。测试后端只能经 Python service 的 `executor=` 依赖注入，生产 CLI 不接受 fake 选择参数。

### 失败边界

主要结构化错误包括 `OUTLINE_STACK_NOT_FOUND`、`OUTLINE_RESOLVE_CONFLICT`、`RULER_*`、`JUDGMENT_*`、`CROSS_STORY_RETRIEVAL`、`FORBIDDEN_PERSISTENT_WRITE` 和 `WORKSPACE_VIOLATION`。错误包含 stage、retryable、安全 source IDs 与摘要，不输出隐藏推理。Ruler 失败不会运行 Judgment；Judgment 失败不会运行 Generator；失败不会留下半套 current-task。

### Judgment 输出合同闭环

活动 Judgment Spec、validator 与真实 prompt 共同使用 `generation-plan-v1.1`。`outline_coverage` 的 canonical 形态固定为 `{expected_node_count, covered_node_count, nodes}`；若模型返回同序 list，只包裹形状并从当前 resolved chapter nodes 重新计算计数，不修改行内容、顺序、importance、treatment 或 disposition。重复、未知、缺失 node ID 直接拒绝；未知字段保留并报错，不能靠删除通过；`complete` 只属于 treatment，不是 disposition。

真实 Judgment 的 attempt 01 在解析前原样保存在 `runtime/attempts/<task_id>/judgment/`。安全 canonicalization 后仍有可修复的 parse/enum/必需字段错误时，系统最多调用一次受限 repair；repair 输入携带完整原响应、合同、结构化错误和不变量，且不能重新判断章节、删改节点或改变 node 7/8、merge/compress、预算与信息释放。attempt 02 再次 canonicalize、正式验证并检查 deterministic invariant diff；失败或漂移均停止在 Generator 前。原生通过与 `PASS_WITH_REPAIR` 必须分开报告。

隔离 E2E 可用 `scripts/run_codex_self_e2e.py --real --resume-from <prior-bundle>` 重放先前已捕获的真实 Ruler 响应，从 Judgment 继续。重放响应仍会重新经过当前 Ruler validator；后续 Judgment、Generator 与 Audit 都是真实调用。Production CLI 的 active Outline/executor 接入仍是独立事项。

### Planning 验证

```powershell
python -m pytest tests\test_planning_pipeline.py -q --basetemp D:\Novel\.test-tmp\planning
python scripts\verify_planning_pipeline.py
python scripts\verify_multi_story_isolation.py
```

`verify_planning_pipeline.py` 实际执行 1–14 号隔离验收场景，并将生产真实执行作为独立的第 15 项报告。确定性 fixture 通过只证明代码接线和结构协议；没有真实 executor 或生产三级 Outline 时，真实验收仍必须标记为 blocked。

## Generator：Skeleton → Rendering → STOP_BEFORE_AUDIT

Generator 的前置条件是当前故事 `runtime/current-task/` 中存在一套完整且通过校验的 Planning 产物，并明确停在 `STOP_BEFORE_GENERATOR`。Generator 不接受原始 Outline、整部 History 或绕过 Planning 的临时提示。

### Spec 与只读检查

```powershell
# 校验持久 Generator Specs、版本关系与 registry 引用
python -m novel_rag.cli generator-spec validate

# 按作品、世界线、任务和场景类型精确选择 active Specs
python -m novel_rag.cli generator-spec select `
  --story-id <story_id> --timeline-id main `
  --task-type chapter_generation --scene-type dialogue

# 只读检查 Planning handoff、Generator/Style 模块和 runtime 目标
python -m novel_rag.cli generator inspect --story-id <story_id>
```

`inspect` 不调用模型、不写 runtime，也不修改索引。Spec selector 只认 module map 与精确 metadata；story override 不会进入其他作品，deprecated 不会被选中，同级 mandatory 冲突会以 `GENERATOR_SPEC_CONFLICT` 停止。

### 两阶段执行

```powershell
# 生产入口；当前未配置真实 executor 时结构化返回 GENERATOR_SKELETON_EXECUTION_FAILED
python -m novel_rag.cli generator run-skeleton `
  --story-id <story_id> --write-runtime

# 仅在 Skeleton runtime 重新校验通过后运行
python -m novel_rag.cli generator run-rendering `
  --story-id <story_id> --write-runtime
```

生产 CLI 不接受 `--fake`。测试 executor 只能通过 Python service 的 `executor=` 依赖注入。Skeleton 必须先通过节点覆盖、预算、B/C/S/A、merge、must happen、forbidden reveal、设定与关系越权校验；Rendering 随后重新验证 Skeleton，并检查节点顺序、覆盖继承、事实等价和强化授权。任何阶段失败都不会写入半套 runtime。

### Runtime 复核

```powershell
python -m novel_rag.cli generator validate-input --story-id <story_id>
python -m novel_rag.cli generator validate-skeleton --story-id <story_id>
python -m novel_rag.cli generator validate-rendering --story-id <story_id>
```

成功 Skeleton 停在 `STOP_BEFORE_RENDERING`；成功 Rendering 写入 `rendered-draft.md`、rendering coverage 与 validation，随后以 `next_stage: audit`、`audit_executed: false`、`STOP_BEFORE_AUDIT` 停止。Generator 不运行 Audit/Revision，不写 History、Character State、World State 或 Outline，也不把 runtime draft 加入索引。

### Draft / Coverage 合同闭环

Skeleton 与 Rendering 必须返回结构化响应，正文 `content` 与 `draft_coverage` 同时产生，但分别验证和保存。权威版本为 `generator-draft-coverage-v1.0`；字段、enum、plan node 清单、预算与 span 规则由代码注入 prompt，禁止模型自造字段或遗漏 `draft_coverage.nodes`。

标准顺序：

```text
真实 stage response
→ 原样保存 attempt 01
→ parse 正文与 coverage
→ safe canonicalization
→ strict coverage validator
→ 可选且最多一次 coverage-only repair
→ 正文/计划不变量检查
→ stage semantic/budget validator
→ 写入 current-task
```

canonicalization 只允许显式别名、单 span 转 list、空 list、计数和已验证 runtime identity/hash 注入。裸 coverage 列表不会被擅自提升为 `nodes`；缺失 node 不会根据正文或关键词自动补齐；未知字段不会静默删除。

span 是零起点、右开区间的 Python 字符范围。每个 plan node 恰有一条 disposition；merge 节点与目标共享 span，且 `merge_with` 保持 generation plan 的原始列表/旧标量形状；C 节点没有 span。coverage 绑定精确 draft hash，正文任何变化都会令 coverage 失效。Rendering 继承 Skeleton 节点身份，只能更新合法 span 和长度，不能改变 importance/treatment/merge/authorization，不能使 B/C 膨胀或回流。Rendering 的 `inherited_from_skeleton` 是必填字段，精确等于完整已验证 Skeleton coverage 的稳定 JSON 哈希；权威 prompt 和 repair 输入直接提供该值，不能以 Skeleton 正文哈希代替。

merge/compress 节点的预算不是隐含阈值：统一预算函数以十进制定点计算 `effective_max_chars=floor(planned_chars × 0.85)`。coverage budget 必须同时携带 `planned_chars`、`compression_ratio`、`effective_max_chars`；真实 Prompt 直接列出每个节点的整数上限，Validator 读取同一函数结果。不得在 Prompt、Validator 或测试中另行复制 0.85 规则。

若 coverage 首次失败且错误可修复，系统调用一次：

```text
generator_skeleton_coverage_repair
# 或
generator_rendering_coverage_repair
```

repair 只返回 `draft_coverage`，不能返回或改写正文，不能重新做 Judgment，也不能改变 generation plan。required node 实际不在正文时必须标记 `missing_in_draft` 并失败；不能把整篇正文映射给所有节点。repair 后正文 hash、计划、节点顺序、node 7 信息释放、node 8 优先级、merge/compress 和 forbidden reveal 全部必须保持不变。第二次仍失败即 `GENERATOR_COVERAGE_REPAIR_FAILED`，Skeleton 阶段停在 Rendering 前，Rendering 阶段停在 Audit 前。

证据目录：

```text
stories/<story_id>/runtime/attempts/<task_id>/generator/
```

其中 attempt 01 永不覆盖；repair 使用 attempt 02 单独记录。结构 coverage 在 Rendering 前必须通过；真实语义 coverage 继续由 Generator validation 和 Audit 判断。E2E 使用新 run ID，并可从已验证的 Planning handoff 恢复，但不会复用旧的非法 coverage。完整链路最终仍在 `STOP_BEFORE_REVISION` 停止，绝不自动执行 Reviser 或正式回写。

### Generator 验证

```powershell
python -m pytest tests\test_generator_*.py -q --basetemp D:\Novel\.test-tmp\generator
python scripts\verify_generator_foundation.py
python scripts\run_retrieval_tests.py
python scripts\verify_multi_story_isolation.py
```

`verify_generator_foundation.py` 执行 21 项结构验收并分开报告 fake 与 real：结构化 fake 通过只说明执行边界、coverage、validator、runtime 和正式资料保护成立；真实 executor 不可用时，真实因果、关系展开、信息释放和文风语义仍标记为阻塞。

## Audit：八层报告 → Revision Plan → STOP_BEFORE_REVISION

Audit 的前置条件是当前故事已有完整 Generator runtime，Rendering validation 为 `valid: true`，并且 `generator-stage.yaml` 明确包含 `audit_executed: false` 和 `STOP_BEFORE_AUDIT`。

### Spec 与只读检查

```powershell
python -m novel_rag.cli audit-spec validate

python -m novel_rag.cli audit-spec select `
  --story-id <story_id> --timeline-id main `
  --task-type chapter_generation --scene-type dialogue

python -m novel_rag.cli audit inspect --story-id <story_id>
```

`inspect` 只检查 Generator handoff、active Audit/Style 模块、八层顺序和五个 runtime 目标，不调用模型、不写文件。deprecated 不生效；story override 不跨库；mandatory 冲突不会静默排序。

### 运行与复核

```powershell
# 生产入口没有 fake；真实 executor 未配置时明确返回 AUDIT_EXECUTION_FAILED
python -m novel_rag.cli audit run --story-id <story_id> --write-runtime

python -m novel_rag.cli audit validate-input --story-id <story_id>
python -m novel_rag.cli audit validate-report --story-id <story_id>

# 只从已有有效报告构建 plan 并输出，不执行修订或正式回写
python -m novel_rag.cli audit build-revision-plan --story-id <story_id>
```

Audit 按 `Ruler → Outline/Canon → 连续性 → 人物 → Judgment → 结构 → 文风 → 句词` 固定顺序产生报告和修订计划。`critical` 或 `major` 必须阻断 release；mandatory dimension 缺失、证据缺失、span 越界、非法 fallback、report/summary/completion 不一致均视为无效报告。有效的失败报告与 plan 可以写入 runtime，但 stage 只能是 `release_blocked`。

所有 Audit 运行均停在 `STOP_BEFORE_REVISION`。本阶段不修改 `rendered-draft.md`，不执行 plan，不更新 History、Character State、World State、Outline 或 Canon，也不重建索引。只有后续 Reviser 验证通过、正文由用户确认后，才进入正式库更新流程。

### Audit 验证

```powershell
python -m pytest tests\test_audit_*.py tests\test_revision_plan.py -q `
  --basetemp D:\Novel\.test-tmp\audit
python scripts\verify_audit_foundation.py
python scripts\run_retrieval_tests.py
python scripts\verify_multi_story_isolation.py
```

测试报告必须区分 static、deterministic fake 与 real semantic execution。静态与 fake 通过不等于文学语义通过；当前真实 executor 不可用时，真实语义 Audit 保持 blocked。

## Runtime：统一事务启动、恢复与检查

Pipeline 命令仍可单独用于开发和 validator 验证；正常的统一运行由 Runtime Service 调度。CLI 只解析参数并调用 service，不包含状态机分支。

### 启动

```powershell
python -m novel_rag.cli runtime start `
  --story-id <story_id> --timeline-id main `
  --volume 4 --chapter 18 `
  --task-id <unique_task_id> --run-id <unique_run_id> `
  --task-type chapter_generation `
  --scene-type dialogue --scene-type relationship `
  --target-length 4000 `
  --model gpt-5.6-sol --reasoning-effort high
```

`start` 创建唯一 task，按 deterministic state machine 自动运行现有 stage，并在首个失败处持久化统一 error envelope。成功时只到 `STOP_BEFORE_REVISION`；不会执行 Reviser 或回写。相同 task_id 再次 start 返回 `RUNTIME_TASK_ALREADY_EXISTS`，不会创建第二份 task。

### Resume 与 Retry

```powershell
python -m novel_rag.cli runtime resume <task_id> --story-id <story_id>
python -m novel_rag.cli runtime retry <task_id> --story-id <story_id> --stage audit
```

Resume 从最新 validated checkpoint 自动选择下一阶段，不把 FAILED 当作 resume；FAILED 必须显式 retry。Retry 只允许当前失败 stage，上游 checkpoint identity/hash 改变即拒绝，旧 attempt 永不覆盖。对 `STOP_BEFORE_REVISION` 执行 resume 是严格 no-op：零模型调用、零语义文件变化，并返回 `already_at_terminal_boundary`。

### Inspect、List、Cancel、Cleanup

```powershell
python -m novel_rag.cli runtime inspect <task_id> --story-id <story_id>
python -m novel_rag.cli runtime list --story <story_id> --status FAILED
python -m novel_rag.cli runtime cancel <task_id> --story-id <story_id>
python -m novel_rag.cli runtime cleanup --story <story_id>
# 只有明确要求清理未提交临时文件时才加 --apply
```

Inspect 显示 identity、状态、当前 stage、最新 checkpoint、attempt 数、artifact path/hash、最后错误、stop reason 和生产写权限，不调用模型。List 支持 story/status 过滤。Cancel 保留 artifact、checkpoint、日志和 raw response；若 orchestrator 正持有锁，会写入 cancel request，并在下一个确定性边界转为 `CANCELLED`。Cancel 后默认不能 resume。Cleanup 默认 dry-run，第一版只识别 FAILED/CANCELLED task 的未提交临时文件，绝不进入 Canon、History、State、Outline 或 production indexes。

### Runtime 验证

```powershell
python -m pytest `
  tests\test_runtime_state_machine.py `
  tests\test_runtime_artifacts.py `
  tests\test_runtime_checkpoint.py `
  tests\test_runtime_resume.py `
  tests\test_runtime_retry.py `
  tests\test_runtime_transaction.py `
  tests\test_runtime_lock.py `
  tests\test_runtime_cancel.py `
  tests\test_runtime_isolation.py `
  tests\test_runtime_cli.py `
  tests\test_runtime_pipeline.py -q
```

单测使用 deterministic fake；`test_runtime_pipeline.py` 额外通过 Existing Pipeline adapter 调用正式 Planning、Generator 与 Audit validators。真实 Runtime E2E 只使用新的 task_id/run_id 执行一次，已有 real-11/12/13 只作为证据，不修改。

### Approval 与 Canonical Writeback

Reviser/Re-Audit 通过后，Runtime 停在 `AWAITING_USER_APPROVAL`。聊天语义、文件名和“最新 draft”都不能授权生产写回；必须运行：

```powershell
python -m novel_rag.cli runtime approve <task_id> `
  --story-id <story_id> `
  --draft-sha256 <exact_revised_draft_artifact_sha256>

python -m novel_rag.cli runtime writeback-dry-run <task_id> `
  --story-id <story_id> `
  --state-delta-proposal <optional-reviewed-proposal.yaml>

python -m novel_rag.cli runtime writeback <task_id> --story-id <story_id>
```

Approval 同时绑定 revised draft、revision plan、Re-Audit report 和 authorized action IDs。dry-run 固定零模型调用、零生产 mutation，生成 state-delta validation、writeback plan、preview 和 validation。commit 前重新验证 approval freshness、Re-Audit release、production manifest、逐目标 CAS、路径白名单、delete 禁令、rollback 完整性和 index-last 顺序。

多文件提交先在 task 的 `writeback-transactions/<transaction_id>/` 构造 after-images、备份和 journal，再按 canonical prose、History、Character State、World State、Outline completion metadata、production index 的唯一顺序提交。崩溃恢复依据 journal 和实际 hashes 决定安全继续或完整 rollback；成功事务的重复 `resume`/`writeback` 返回 `already_committed`，零模型调用、零 mutation、零重复事件。

GUI approval、多人审批、distributed/cloud transaction、streaming Writeback、自动二次 Reviser、后台队列、分布式 worker 和并行模型 stage 仍是明确的未来边界。

## 进入正式库的前置条件

只有用户明确确认的正文才能标记为 `canon`。初稿、讨论记录、Agent 推测及尚未发生的大纲内容都不能更新当前状态。

## 固定顺序

1. 用户确认章节为正式版本。
2. 按场景拆分正文并写入 `history/volume-XX/chapter-XXX/`。
3. 提取主要角色变化，生成人工待审的 change log。
4. 人工核对变化证据只来自已确认正文。
5. 保存章节后完整角色快照，并以版本化方式更新 `character-state/current`。
6. 提取地点、阵营和全局变化，人工审核后更新 `world-state`。
7. 更新未解决事件与伏笔。
8. 将已执行的大纲节点生成新版本；旧版标记 `deprecated` 并由 `supersedes` 串联。
9. 保存用户对本章的长期反馈。
10. 执行 `novel-rag validate --story <story_id>`、全量 `novel-rag index` 和该小说固定检索测试。

## 版本规则

- 不无痕覆盖正式资料。
- 新版本设置新的 `document_id`、递增 `version`，并用 `supersedes` 指向旧文档 ID。
- 被替代版本改为 `deprecated`。
- `character-state/current` 每个 `story_id + timeline_id + variant_id` 只能有一个 active 文档。
- 全局文风审计放在 `shared/style-audit`；仅本作生效的文风覆盖放在 `system-overrides/style-audit`。
- 本小说的 `version-map.yaml` 不得指向共享层或其他小说文档。

## 人工审核表

- [ ] 正文已由用户明确确认。
- [ ] 每条状态变化有对应章节/场景证据。
- [ ] 没有从未来大纲推导当前事实。
- [ ] 没有混入其他世界线角色版本。
- [ ] 所有写入均位于正确的 `stories/<story_id>/`，metadata.story_id 与目录一致。
- [ ] 旧版本已标记 deprecated，supersedes 链正确。
- [ ] 检索测试未召回 draft、deprecated 或 archived 内容。
