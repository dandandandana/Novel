# Codex Self-Run E2E Acceptance

## 总体结果
- status: REAL_JUDGMENT_FAIL
- run_id: 20260727-real-03-r3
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
- runtime bundle: D:\Novel\tests\runtime\e2e-20260727-real-03-r3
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
message: 'Outline Stack source 越界: D:\Novel\tests\runtime\e2e-20260727-real-02\fixture-library\stories\codex-e2e-fixture\outline\series\main.yaml'
code: WORKSPACE_VIOLATION
stage: workspace
retryable: false
details: {}
traceback: "Traceback (most recent call last):\n  File \"D:\\Novel\\novel_rag\\planning.py\"\
  , line 221, in _ensure_child\n    target.relative_to(root)\n  File \"C:\\Users\\\
  dandandandana\\AppData\\Local\\Programs\\Python\\Python310\\lib\\pathlib.py\", line\
  \ 816, in relative_to\n    raise ValueError(\"{!r} is not in the subpath of {!r}\"\
  \nValueError: 'D:\\\\Novel\\\\tests\\\\runtime\\\\e2e-20260727-real-02\\\\fixture-library\\\
  \\stories\\\\codex-e2e-fixture\\\\outline\\\\series\\\\main.yaml' is not in the\
  \ subpath of 'D:\\\\Novel\\\\tests\\\\runtime\\\\e2e-20260727-real-03-r3\\\\fixture-library\\\
  \\stories\\\\codex-e2e-fixture\\\\outline' OR one path is relative and the other\
  \ is absolute.\n\nThe above exception was the direct cause of the following exception:\n\
  \nTraceback (most recent call last):\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 1006, in main\n    raise exc\n  File \"D:\\Novel\\scripts\\run_codex_self_e2e.py\"\
  , line 998, in main\n    validate_planning_runtime(library, index_root, story_id=STORY_ID)\n\
  \  File \"D:\\Novel\\novel_rag\\planning.py\", line 1729, in validate_planning_runtime\n\
  \    if any(\n  File \"D:\\Novel\\novel_rag\\planning.py\", line 1731, in <genexpr>\n\
  \    or not _ensure_child(Path(str(row.get(\"path\", \"\"))), outline_root, \"Outline\
  \ Stack source\").is_file()\n  File \"D:\\Novel\\novel_rag\\planning.py\", line\
  \ 223, in _ensure_child\n    raise PlanningPipelineError(\"WORKSPACE_VIOLATION\"\
  , \"workspace\", f\"{label} 越界: {target}\") from exc\nnovel_rag.planning.PlanningPipelineError:\
  \ Outline Stack source 越界: D:\\Novel\\tests\\runtime\\e2e-20260727-real-02\\fixture-library\\\
  stories\\codex-e2e-fixture\\outline\\series\\main.yaml\n"
