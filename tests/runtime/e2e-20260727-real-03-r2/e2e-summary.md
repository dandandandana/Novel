# Codex Self-Run E2E Acceptance

## 总体结果
- status: REAL_JUDGMENT_FAIL
- run_id: 20260727-real-03-r2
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
- runtime bundle: D:\Novel\tests\runtime\e2e-20260727-real-03-r2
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
message: 'Codex CLI failed (1): 2026-07-27T01:15:03.044920Z  WARN codex_core::shell_snapshot:
  Failed to create shell snapshot for powershell: Shell snapshot not supported yet
  for PowerShell'
code: JUDGMENT_EXECUTION_FAILED
stage: judgment
retryable: true
details: {}
traceback: "Traceback (most recent call last):\n  File \"D:\\Novel\\novel_rag\\planning.py\"\
  , line 1103, in call\n    return executor.run(stage, judgment_modules.system_spec,\
  \ payload, judgment_modules.output_schema)\n  File \"D:\\Novel\\novel_rag\\codex_executor.py\"\
  , line 352, in run\n    raise _provider_failure(stage, f\"Codex CLI failed ({completed.returncode}):\
  \ {message}\", retryable=True)\nnovel_rag.planning.PlanningExecutorFailure: Codex\
  \ CLI failed (1): 2026-07-27T01:15:03.044920Z  WARN codex_core::shell_snapshot:\
  \ Failed to create shell snapshot for powershell: Shell snapshot not supported yet\
  \ for PowerShell\n\nThe above exception was the direct cause of the following exception:\n\
  \nTraceback (most recent call last):\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 1006, in main\n    raise exc\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 987, in main\n    run_resumed_planning(\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 755, in run_resumed_planning\n    generation_plan = run_judgment_stage(\n\
  \  File \"D:\\Novel\\novel_rag\\planning.py\", line 1112, in run_judgment_stage\n\
  \    response = call(\"judgment\", judgment_input)\n  File \"D:\\Novel\\novel_rag\\\
  planning.py\", line 1106, in call\n    raise PlanningPipelineError(code, stage,\
  \ str(exc), retryable=exc.retryable) from exc\nnovel_rag.planning.PlanningPipelineError:\
  \ Codex CLI failed (1): 2026-07-27T01:15:03.044920Z  WARN codex_core::shell_snapshot:\
  \ Failed to create shell snapshot for powershell: Shell snapshot not supported yet\
  \ for PowerShell\n"
