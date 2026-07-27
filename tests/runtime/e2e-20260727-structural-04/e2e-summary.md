# Codex Self-Run E2E Acceptance

## 总体结果
- status: STRUCTURAL_FAIL
- run_id: 20260727-structural-04
- real_executor: None
- test_story: codex-e2e-fixture
- coordinate: main / volume 4 / chapter 18 / scene null

## Foundation 门禁
- Outline: passed
- Planning: passed
- Generator: passed
- Audit: passed

## Structural Fake 回归
- command: scripts/run_codex_self_e2e.py --real
- result: not_run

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
- runtime bundle: D:\Novel\tests\runtime\e2e-20260727-structural-04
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
message: '出现禁止阶段产物: [''audit-input.yaml'', ''audit-module-selection.yaml'', ''audit-report.yaml'',
  ''audit-stage.yaml'', ''rendered-draft.md'', ''revision-plan.yaml'', ''skeleton-draft.md'',
  ''skeleton-validation.yaml'']'
code: STOP_BEFORE_GENERATOR
stage: runtime_validation
retryable: false
details: {}
traceback: "Traceback (most recent call last):\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 793, in main\n    run[\"structural\"] = run_fake_chain(library, index_root,\
  \ bundle, before)\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\", line 469,\
  \ in run_fake_chain\n    \"planning\": validate_planning_runtime(library, index_root,\
  \ story_id=STORY_ID),\n  File \"D:\\Novel\\novel_rag\\planning.py\", line 1576,\
  \ in validate_planning_runtime\n    raise PlanningPipelineError(\"STOP_BEFORE_GENERATOR\"\
  , \"runtime_validation\", f\"出现禁止阶段产物: {forbidden}\")\nnovel_rag.planning.PlanningPipelineError:\
  \ 出现禁止阶段产物: ['audit-input.yaml', 'audit-module-selection.yaml', 'audit-report.yaml',\
  \ 'audit-stage.yaml', 'rendered-draft.md', 'revision-plan.yaml', 'skeleton-draft.md',\
  \ 'skeleton-validation.yaml']\n"
