# Codex Self-Run E2E Acceptance

## 总体结果
- status: REAL_JUDGMENT_FAIL
- run_id: 20260727-real-03
- real_executor: novel_rag.codex_executor.CodexStageExecutor
- test_story: codex-e2e-fixture
- coordinate: main / volume 4 / chapter 18 / scene null

## Foundation 门禁
- Outline: passed
- Planning: passed
- Generator: passed
- Audit: passed

## Structural Fake 回归
- command: scripts/run_codex_self_e2e.py --real
- result: passed

## Real Planning
- Ruler: not_run
- Judgment: not_run
- node coverage: n/a
- node 7: n/a
- node 8: n/a
- merge/compress: n/a
- scene outline missing: n/a

## Real Generator
- skeleton: not_run
- rendering: not_run
- B compression: n/a
- C exclusion: n/a
- S/A authorization: validator enforced
- unauthorized additions: n/a

## Real Audit
- result: not_run
- highest severity: n/a
- mandatory dimensions: n/a
- evidence completeness: n/a
- release_allowed: n/a
- revision order: facts/structure before style/wording
- STOP_BEFORE_REVISION: n/a

## 产物
- runtime bundle: D:\Novel\tests\runtime\e2e-20260727-real-03
- skeleton: generator/skeleton-draft.md
- rendered: generator/rendered-draft.md
- audit report: audit/audit-report.yaml
- revision plan: audit/revision-plan.yaml

## 生产资料保护
- before manifest: production-manifest-before.yaml
- after manifest: production-manifest-after.yaml
- diff: True

## 测试结果
- unit: recorded in final parent acceptance run
- retrieval: recorded in final parent acceptance run
- isolation: recorded in final parent acceptance run
- workspace: True

## 实现修复
- Codex CLI adapter does not pass provider-neutral open object contracts as invalid strict JSON Schema; repository validators remain authoritative.

## 内容问题
- 无

## 未解决问题
type: PlanningPipelineError
message: execution_contract 校验失败
code: RULER_OUTPUT_INVALID
stage: execution_contract_validation
retryable: false
details:
  errors:
  - outline_binding.resolved_contract_id 不匹配
  - outline_binding.stack_sources 未完整绑定当前 Stack
  - 'chapter node source_trace 不属于当前 Stack: node-a4aff6f781f9bd3b'
  - 'chapter node source_trace 不属于当前 Stack: node-8a7845f55789869f'
  - 'chapter node source_trace 不属于当前 Stack: node-ef5eebca532551d7'
  - 'chapter node source_trace 不属于当前 Stack: node-a02bd36528ccf13f'
  - 'chapter node source_trace 不属于当前 Stack: node-6581e404529e06ae'
  - 'chapter node source_trace 不属于当前 Stack: node-c790135a5ce49ac7'
  - 'chapter node source_trace 不属于当前 Stack: node-77519e04c98f9c25'
  - 'chapter node source_trace 不属于当前 Stack: node-a1de2773ddaa6a73'
  - 'chapter node source_trace 不属于当前 Stack: node-d24e0ab43a24fbb7'
  - 'chapter node source_trace 不属于当前 Stack: node-1817ebc06e3fa82c'
traceback: "Traceback (most recent call last):\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 877, in main\n    raise exc\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 866, in main\n    planning_result = run_planning_pipeline(\n  File \"D:\\\
  Novel\\novel_rag\\planning.py\", line 1524, in run_planning_pipeline\n    execution_validation\
  \ = validate_execution_contract(\n  File \"D:\\Novel\\novel_rag\\planning.py\",\
  \ line 935, in validate_execution_contract\n    raise PlanningPipelineError(\nnovel_rag.planning.PlanningPipelineError:\
  \ execution_contract 校验失败\n"
