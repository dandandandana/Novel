# Codex Self-Run E2E Acceptance

## 总体结果
- status: REAL_SKELETON_COVERAGE_FAIL
- run_id: 20260727-real-05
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
- runtime bundle: D:\Novel\tests\runtime\e2e-20260727-real-05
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
stage: skeleton_coverage_repair
task_id: planning-f2c449f66e17c07c
retryable: false
source_ids:
- node-a4aff6f781f9bd3b
- node-8a7845f55789869f
- node-ef5eebca532551d7
- node-a02bd36528ccf13f
- node-6581e404529e06ae
- node-c790135a5ce49ac7
- node-77519e04c98f9c25
- node-a1de2773ddaa6a73
- node-d24e0ab43a24fbb7
- node-1817ebc06e3fa82c
- node-a4aff6f781f9bd3b
- node-a02bd36528ccf13f
- node-c790135a5ce49ac7
attempt: 2
path: draft_coverage.nodes[0].merge_with
plan_node_ids:
- node-a4aff6f781f9bd3b
- node-8a7845f55789869f
- node-ef5eebca532551d7
- node-a02bd36528ccf13f
- node-6581e404529e06ae
- node-c790135a5ce49ac7
- node-77519e04c98f9c25
- node-a1de2773ddaa6a73
- node-d24e0ab43a24fbb7
- node-1817ebc06e3fa82c
- node-a4aff6f781f9bd3b
- '[''node-8a7845f55789869f'']'
- node-a02bd36528ccf13f
- '[''node-6581e404529e06ae'']'
- node-c790135a5ce49ac7
- '[''node-77519e04c98f9c25'']'
details:
  coverage_validation:
    valid: false
    contract_version: generator-draft-coverage-v1.0
    stage: skeleton
    node_count: 10
    expected_node_count: 10
    issues:
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes[0].merge_with
      message: merge_with differs from generation_plan
      retryable: true
      plan_node_ids:
      - node-a4aff6f781f9bd3b
      source_ids:
      - node-a4aff6f781f9bd3b
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes[1].merge_with
      message: merge_with differs from generation_plan
      retryable: true
      plan_node_ids:
      - node-8a7845f55789869f
      source_ids:
      - node-8a7845f55789869f
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes[2].merge_with
      message: merge_with differs from generation_plan
      retryable: true
      plan_node_ids:
      - node-ef5eebca532551d7
      source_ids:
      - node-ef5eebca532551d7
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes[3].merge_with
      message: merge_with differs from generation_plan
      retryable: true
      plan_node_ids:
      - node-a02bd36528ccf13f
      source_ids:
      - node-a02bd36528ccf13f
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes[4].merge_with
      message: merge_with differs from generation_plan
      retryable: true
      plan_node_ids:
      - node-6581e404529e06ae
      source_ids:
      - node-6581e404529e06ae
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes[5].merge_with
      message: merge_with differs from generation_plan
      retryable: true
      plan_node_ids:
      - node-c790135a5ce49ac7
      source_ids:
      - node-c790135a5ce49ac7
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes[6].merge_with
      message: merge_with differs from generation_plan
      retryable: true
      plan_node_ids:
      - node-77519e04c98f9c25
      source_ids:
      - node-77519e04c98f9c25
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes[7].merge_with
      message: merge_with differs from generation_plan
      retryable: true
      plan_node_ids:
      - node-a1de2773ddaa6a73
      source_ids:
      - node-a1de2773ddaa6a73
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes[8].merge_with
      message: merge_with differs from generation_plan
      retryable: true
      plan_node_ids:
      - node-d24e0ab43a24fbb7
      source_ids:
      - node-d24e0ab43a24fbb7
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes[9].merge_with
      message: merge_with differs from generation_plan
      retryable: true
      plan_node_ids:
      - node-1817ebc06e3fa82c
      source_ids:
      - node-1817ebc06e3fa82c
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes
      message: merged node does not share its target span
      retryable: true
      plan_node_ids:
      - node-a4aff6f781f9bd3b
      - '[''node-8a7845f55789869f'']'
      source_ids:
      - node-a4aff6f781f9bd3b
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes
      message: merged node does not share its target span
      retryable: true
      plan_node_ids:
      - node-a02bd36528ccf13f
      - '[''node-6581e404529e06ae'']'
      source_ids:
      - node-a02bd36528ccf13f
    - code: GENERATOR_COVERAGE_PLAN_MISMATCH
      path: draft_coverage.nodes
      message: merged node does not share its target span
      retryable: true
      plan_node_ids:
      - node-c790135a5ce49ac7
      - '[''node-77519e04c98f9c25'']'
      source_ids:
      - node-c790135a5ce49ac7
    coverage_check_mode:
      structural: failed
      semantic: deferred_to_generator_semantic_validation_and_audit
  cause_code: GENERATOR_COVERAGE_PLAN_MISMATCH
traceback: "Traceback (most recent call last):\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 1153, in main\n    raise exc\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 1124, in main\n    run_generator_skeleton_pipeline(\n  File \"D:\\Novel\\\
  novel_rag\\generator.py\", line 2109, in run_generator_skeleton_pipeline\n    skeleton_output,\
  \ coverage_repair = _prepare_stage_coverage(\n  File \"D:\\Novel\\novel_rag\\generator.py\"\
  , line 1692, in _prepare_stage_coverage\n    _raise_coverage_validation(\n  File\
  \ \"D:\\Novel\\novel_rag\\generator.py\", line 1553, in _raise_coverage_validation\n\
  \    raise GeneratorPipelineError(\nnovel_rag.generator.GeneratorPipelineError:\
  \ Coverage-only repair failed\n"
