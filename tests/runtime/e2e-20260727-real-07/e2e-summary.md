# Codex Self-Run E2E Acceptance

## 总体结果
- status: REAL_SKELETON_FAIL
- run_id: 20260727-real-07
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
- Ruler: passed
- Judgment: passed
- node coverage: 10
- node 7: controlled
- node 8: ['S']
- merge/compress: True
- scene outline missing: True

## Real Generator
- skeleton: not_run
- rendering: not_run
- coverage-only repair: not_run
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
- runtime bundle: D:\Novel\tests\runtime\e2e-20260727-real-07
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
type: GeneratorPipelineError
message: 'Codex CLI failed (1): 2026-07-27T05:10:48.839049Z  WARN codex_core_plugins::manifest:
  ignoring interface.defaultPrompt: maximum of 3 prompts is supported path=file:///C:/Users/dandandandana/.codex/plugins/cache/openai-primary-runtime/template-creator/26.723.12215/.codex-plugin/plugin.json'
code: GENERATOR_SKELETON_EXECUTION_FAILED
stage: generator_skeleton
task_id: planning-f2c449f66e17c07c
retryable: true
source_ids: []
attempt: null
path: null
plan_node_ids: []
details:
  executor_kind: provider
traceback: "Traceback (most recent call last):\n  File \"D:\\Novel\\novel_rag\\generator.py\"\
  , line 920, in _run_generator_stage\n    raw = executor.run(protocol_stage, system_spec,\
  \ payload, _stage_output_schema(root, stage))\n  File \"D:\\Novel\\novel_rag\\codex_executor.py\"\
  , line 393, in run\n    raise _provider_failure(stage, f\"Codex CLI failed ({completed.returncode}):\
  \ {message}\", retryable=True)\nnovel_rag.generator.GeneratorExecutorFailure: Codex\
  \ CLI failed (1): 2026-07-27T05:10:48.839049Z  WARN codex_core_plugins::manifest:\
  \ ignoring interface.defaultPrompt: maximum of 3 prompts is supported path=file:///C:/Users/dandandandana/.codex/plugins/cache/openai-primary-runtime/template-creator/26.723.12215/.codex-plugin/plugin.json\n\
  \nThe above exception was the direct cause of the following exception:\n\nTraceback\
  \ (most recent call last):\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 1153, in main\n    raise exc\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 1124, in main\n    run_generator_skeleton_pipeline(\n  File \"D:\\Novel\\\
  novel_rag\\generator.py\", line 2094, in run_generator_skeleton_pipeline\n    skeleton_output\
  \ = run_skeleton_stage(\n  File \"D:\\Novel\\novel_rag\\generator.py\", line 962,\
  \ in run_skeleton_stage\n    return _run_generator_stage(\n  File \"D:\\Novel\\\
  novel_rag\\generator.py\", line 925, in _run_generator_stage\n    raise GeneratorPipelineError(\n\
  novel_rag.generator.GeneratorPipelineError: Codex CLI failed (1): 2026-07-27T05:10:48.839049Z\
  \  WARN codex_core_plugins::manifest: ignoring interface.defaultPrompt: maximum\
  \ of 3 prompts is supported path=file:///C:/Users/dandandandana/.codex/plugins/cache/openai-primary-runtime/template-creator/26.723.12215/.codex-plugin/plugin.json\n"
