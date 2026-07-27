# Codex Self-Run E2E Acceptance

## 总体结果
- status: REAL_GENERATOR_FAIL
- run_id: 20260727-real-03-final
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
- runtime bundle: D:\Novel\tests\runtime\e2e-20260727-real-03-final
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
message: draft_coverage.nodes is missing
code: GENERATOR_NODE_COVERAGE_INCOMPLETE
stage: skeleton_validation
task_id: planning-f2c449f66e17c07c
retryable: false
details: {}
traceback: "Traceback (most recent call last):\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 1139, in main\n    raise exc\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 1124, in main\n    run_generator_skeleton_pipeline(\n  File \"D:\\Novel\\\
  novel_rag\\generator.py\", line 1757, in run_generator_skeleton_pipeline\n    validation\
  \ = validate_skeleton(generator_input_wrapper[\"generator_input\"], skeleton_output)\n\
  \  File \"D:\\Novel\\novel_rag\\generator.py\", line 1258, in validate_skeleton\n\
  \    coverage, declarations, errors, codes = _validate_common_output(\n  File \"\
  D:\\Novel\\novel_rag\\generator.py\", line 1062, in _validate_common_output\n  \
  \  coverage = build_draft_coverage(\n  File \"D:\\Novel\\novel_rag\\generator.py\"\
  , line 995, in build_draft_coverage\n    raise GeneratorPipelineError(\nnovel_rag.generator.GeneratorPipelineError:\
  \ draft_coverage.nodes is missing\n"
