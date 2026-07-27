# Codex Self-Run E2E Acceptance

## 总体结果
- status: REAL_RENDERING_COVERAGE_FAIL
- run_id: 20260727-real-06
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
- runtime bundle: D:\Novel\tests\runtime\e2e-20260727-real-06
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
message: Coverage-only repair failed
code: GENERATOR_COVERAGE_REPAIR_FAILED
stage: rendering_coverage_repair
task_id: planning-f2c449f66e17c07c
retryable: false
source_ids: []
attempt: 2
path: draft_coverage.inherited_from_skeleton
plan_node_ids: []
details:
  coverage_validation:
    valid: false
    contract_version: generator-draft-coverage-v1.0
    stage: rendering
    node_count: 10
    expected_node_count: 10
    issues:
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.inherited_from_skeleton
      message: rendering coverage is not bound to validated skeleton coverage
      retryable: true
      plan_node_ids: []
      source_ids: []
    coverage_check_mode:
      structural: failed
      semantic: deferred_to_generator_semantic_validation_and_audit
  cause_code: GENERATOR_COVERAGE_PLAN_MISMATCH
traceback: "Traceback (most recent call last):\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 1153, in main\n    raise exc\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 1128, in main\n    run_generator_rendering_pipeline(\n  File \"D:\\Novel\\\
  novel_rag\\generator.py\", line 2242, in run_generator_rendering_pipeline\n    rendering_output,\
  \ coverage_repair = _prepare_stage_coverage(\n  File \"D:\\Novel\\novel_rag\\generator.py\"\
  , line 1691, in _prepare_stage_coverage\n    _raise_coverage_validation(\n  File\
  \ \"D:\\Novel\\novel_rag\\generator.py\", line 1552, in _raise_coverage_validation\n\
  \    raise GeneratorPipelineError(\nnovel_rag.generator.GeneratorPipelineError:\
  \ Coverage-only repair failed\n"
