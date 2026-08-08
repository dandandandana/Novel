from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import INDEX_ROOT, LIBRARY_ROOT
from .audit import (
    AuditPipelineError,
    build_revision_plan_runtime,
    inspect_audit,
    run_audit_pipeline,
    select_audit_specs,
    validate_audit_input_runtime,
    validate_audit_report_runtime,
    validate_audit_specs,
)
from .documents import read_yaml_mapping, registered_story_ids
from .index import rebuild_isolated_indexes, search_isolated
from .generator import (
    GeneratorPipelineError,
    inspect_generator,
    run_generator_rendering_pipeline,
    run_generator_skeleton_pipeline,
    select_generator_specs,
    validate_generator_input_runtime,
    validate_generator_rendering_runtime,
    validate_generator_skeleton_runtime,
    validate_generator_specs,
)
from .outline import (
    OutlineConflictError,
    OutlineError,
    get_outline_stack,
    import_outline_documents,
    normalize_sources,
    resolve_outline_contract,
    validate_outline_documents,
    write_resolved_contract,
)
from .planning import (
    PlanningPipelineError,
    build_planning_request,
    inspect_planning_pipeline,
    run_planning_pipeline,
    validate_planning_runtime,
)
from .scaffold import create_story
from .service import load_valid_documents
from .runtime import STAGE_REGISTRY, RuntimeOrchestratorError, RuntimeState
from .runtime_service import codex_runtime_service


def _paths(args: argparse.Namespace) -> tuple[Path, Path]:
    library = Path(args.library).resolve()
    index = Path(args.index).resolve() if args.index else library / "index"
    return library, index


def _workspace_root(args: argparse.Namespace, library: Path) -> Path:
    configured = getattr(args, "workspace_root", None)
    return Path(configured).resolve() if configured else library.resolve().parent


def command_validate(args: argparse.Namespace) -> int:
    documents, issues = load_valid_documents(
        Path(args.library).resolve(),
        story_id=getattr(args, "story", None),
    )
    for issue in issues:
        print(f"ERROR {issue.path}: {issue.message}")
    print(f"校验完成: {len(documents)} 个有效文档, {len(issues)} 个问题")
    return 1 if issues else 0


def command_index(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    documents, issues = load_valid_documents(library)
    if issues:
        for issue in issues:
            print(f"ERROR {issue.path}: {issue.message}")
        print("存在校验错误，索引未更新。")
        return 1
    results = rebuild_isolated_indexes(index_path, documents, registered_story_ids(library))
    total_documents = sum(result.document_count for result in results)
    total_chunks = sum(result.chunk_count for result in results)
    for result in results:
        print(
            f"索引分区: {result.scope} -> {result.document_count} 个文档, "
            f"{result.chunk_count} 个分块 -> {result.path}"
        )
    print(f"索引完成: {len(results)} 个隔离分区, {total_documents} 个文档, {total_chunks} 个分块")
    return 0


def command_search(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    if args.story not in registered_story_ids(library):
        print(f"ERROR 未注册 story_id: {args.story}")
        return 1
    timeline_rows = read_yaml_mapping(
        library / "stories" / args.story / "registry" / "timelines.yaml"
    ).get("timelines", [])
    if not any(
        isinstance(row, dict)
        and row.get("story_id") == args.story
        and row.get("timeline_id") == args.timeline
        for row in timeline_rows if isinstance(timeline_rows, list)
    ):
        print(f"ERROR 未注册 timeline_id: {args.story}/{args.timeline}")
        return 1
    results = search_isolated(
        index_path,
        args.query,
        args.story,
        args.timeline,
        document_types=args.type,
        statuses=args.status,
        limit=args.limit,
        include_shared=not args.no_shared,
    )
    output = [{
        "document_id": item.document_id, "title": item.title, "document_type": item.document_type,
        "status": item.status, "score": item.score, "source_file": item.source_file,
        "content": item.content, "metadata": item.metadata,
    } for item in results]
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


def command_list_stories(args: argparse.Namespace) -> int:
    library = Path(args.library).resolve()
    rows = read_yaml_mapping(library / "registry" / "stories.yaml").get("stories", [])
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def command_create_story(args: argparse.Namespace) -> int:
    root = create_story(
        Path(args.library).resolve(),
        story_id=args.story_id,
        title=args.title,
        timeline_id=args.timeline,
        timeline_name=args.timeline_name,
        language=args.language,
        inherit_shared=not args.no_shared,
    )
    print(f"小说隔离目录已创建: {root}")
    return 0


def _outline_defaults(args: argparse.Namespace) -> dict[str, object]:
    return {
        "story_id": getattr(args, "story_id", None),
        "timeline_id": getattr(args, "timeline_id", None),
        "level": getattr(args, "level", None),
        "volume": getattr(args, "volume", None),
        "chapter": getattr(args, "chapter", None),
        "scene": getattr(args, "scene", None),
        "title": getattr(args, "title", None),
        "outline_id": getattr(args, "outline_id", None),
        "version": getattr(args, "version", None),
        "status": getattr(args, "status", None),
    }


def _print_yaml(value: object) -> None:
    import yaml

    print(yaml.safe_dump(value, allow_unicode=True, sort_keys=False, width=120).rstrip())


def command_outline_import(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    workspace_root = _workspace_root(args, library)
    try:
        documents = normalize_sources(
            [Path(value) for value in args.sources],
            workspace_root=workspace_root,
            **_outline_defaults(args),
        )
        report = import_outline_documents(
            library, index_path, documents,
            dry_run=args.dry_run, replace=args.replace, new_version=args.new_version,
            workspace_root=workspace_root,
        )
    except (OutlineError, OSError) as exc:
        payload: dict[str, object] = {"error": str(exc)}
        if isinstance(exc, OutlineConflictError):
            payload["conflicts"] = exc.conflicts
        _print_yaml(payload)
        return 1
    _print_yaml(report)
    return 0


def command_outline_validate(args: argparse.Namespace) -> int:
    library, _ = _paths(args)
    workspace_root = _workspace_root(args, library)
    try:
        if args.sources:
            documents = normalize_sources(
                [Path(value) for value in args.sources],
                workspace_root=workspace_root,
                **_outline_defaults(args),
            )
            errors = validate_outline_documents(library, documents, workspace_root=workspace_root)
            result = {"outline_validation": {"valid": not errors, "documents": len(documents), "errors": errors}}
        else:
            if not args.story_id:
                raise OutlineError("校验已入库 Outline 时必须提供 --story-id")
            _, issues = load_valid_documents(library, story_id=args.story_id)
            errors = [f"{issue.path}: {issue.message}" for issue in issues]
            result = {"outline_validation": {"valid": not errors, "documents": None, "errors": errors}}
    except (OutlineError, OSError) as exc:
        _print_yaml({"outline_validation": {"valid": False, "errors": [str(exc)]}})
        return 1
    _print_yaml(result)
    return 0 if not errors else 1


def command_outline_stack(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    workspace_root = _workspace_root(args, library)
    try:
        stack = get_outline_stack(
            library, index_path, story_id=args.story_id, timeline_id=args.timeline_id,
            volume=args.volume, chapter=args.chapter, scene=args.scene,
            workspace_root=workspace_root,
        )
    except (OutlineError, OSError) as exc:
        payload: dict[str, object] = {"error": str(exc)}
        if isinstance(exc, OutlineConflictError):
            payload["conflicts"] = exc.conflicts
        _print_yaml(payload)
        return 1
    _print_yaml(stack.as_dict())
    return 0


def command_outline_resolve(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    workspace_root = _workspace_root(args, library)
    try:
        stack = get_outline_stack(
            library, index_path, story_id=args.story_id, timeline_id=args.timeline_id,
            volume=args.volume, chapter=args.chapter, scene=args.scene,
            workspace_root=workspace_root,
        )
        result = resolve_outline_contract(stack)
        if args.output and not args.dry_run:
            target = write_resolved_contract(
                library,
                args.story_id,
                Path(args.output),
                result,
                workspace_root=workspace_root,
            )
            result = {**result, "runtime_output": str(target)}
    except (OutlineError, OSError) as exc:
        payload: dict[str, object] = {"error": str(exc)}
        if isinstance(exc, OutlineConflictError):
            payload["conflicts"] = exc.conflicts
        _print_yaml(payload)
        return 1
    _print_yaml(result)
    return 0


def _planning_request_from_args(args: argparse.Namespace) -> dict[str, object]:
    return build_planning_request(
        story_id=args.story_id,
        timeline_id=args.timeline_id,
        arc=args.arc,
        volume=args.volume,
        chapter=args.chapter,
        scene=args.scene,
        task_type=args.task_type,
        scene_types=args.scene_type,
        start_point=args.start_point,
        end_point=args.end_point,
        target_length=args.target_length,
        output_mode=args.output_mode,
        user_request=args.user_request,
    )


def _planning_failure(exc: Exception) -> int:
    if isinstance(exc, PlanningPipelineError):
        _print_yaml(exc.as_dict())
    else:
        _print_yaml({
            "planning_error": {
                "code": "RULER_EXECUTION_FAILED",
                "stage": "planning",
                "message": str(exc),
                "retryable": False,
                "source_ids": [],
                "details": {},
            }
        })
    return 1


def command_planning_inspect(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    workspace_root = _workspace_root(args, library)
    try:
        result = inspect_planning_pipeline(
            library,
            index_path,
            _planning_request_from_args(args),
            workspace_root=workspace_root,
        )
    except (PlanningPipelineError, OSError) as exc:
        return _planning_failure(exc)
    _print_yaml(result)
    return 0


def command_planning_run(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    workspace_root = _workspace_root(args, library)
    try:
        result = run_planning_pipeline(
            library,
            index_path,
            _planning_request_from_args(args),
            executor=None,
            write_runtime=args.write_runtime,
            dry_run=args.dry_run,
            workspace_root=workspace_root,
        )
    except (PlanningPipelineError, OSError) as exc:
        return _planning_failure(exc)
    if args.stdout or args.dry_run:
        _print_yaml(result)
    else:
        payload = result.get("planning_result", {})
        _print_yaml({
            "planning_run": {
                "status": "passed",
                "request_id": payload.get("task_identity", {}).get("request_id"),
                "runtime_path": payload.get("runtime_path"),
                "next_stage": payload.get("next_stage"),
                "generator_executed": payload.get("generator_executed"),
            }
        })
    return 0


def command_planning_validate(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = validate_planning_runtime(library, index_path, story_id=args.story_id)
    except (PlanningPipelineError, OSError) as exc:
        return _planning_failure(exc)
    _print_yaml(result)
    return 0


def _runtime_service(args: argparse.Namespace):
    library, index_path = _paths(args)
    return codex_runtime_service(
        library,
        index_path,
        workspace_root=Path(args.workspace).resolve(),
        model=args.model,
        reasoning_effort=args.reasoning_effort,
        timeout_seconds=args.timeout,
        executable=args.codex_executable,
    )


def _runtime_failure(exc: Exception) -> int:
    if isinstance(exc, RuntimeOrchestratorError):
        _print_yaml(exc.as_dict())
    else:
        _print_yaml({"runtime_error": {"code": "RUNTIME_TRANSACTION_FAILED", "stage": "runtime", "task_id": None, "attempt": None, "retryable": False, "message": str(exc), "source_ids": [], "details": {}}})
    return 1


def command_runtime_start(args: argparse.Namespace) -> int:
    try:
        request = _planning_request_from_args(args)
        if args.task_id:
            request["request_id"] = args.task_id
            request["task_id"] = args.task_id
        executor_config = {"provider": "codex"}
        if args.model is not None:
            executor_config["model"] = args.model
        if args.reasoning_effort is not None:
            executor_config["reasoning_effort"] = args.reasoning_effort
        result = _runtime_service(args).start(
            request,
            run_id=args.run_id,
            executor=executor_config,
        )
    except Exception as exc:
        return _runtime_failure(exc)
    _print_yaml(result)
    return 0


def command_runtime_resume(args: argparse.Namespace) -> int:
    try:
        result = _runtime_service(args).resume(args.task_id, story_id=args.story_id)
    except Exception as exc:
        return _runtime_failure(exc)
    _print_yaml(result)
    return 0


def command_runtime_retry(args: argparse.Namespace) -> int:
    try:
        result = _runtime_service(args).retry(args.task_id, stage=args.stage, story_id=args.story_id)
    except Exception as exc:
        return _runtime_failure(exc)
    _print_yaml(result)
    return 0


def command_runtime_authorize_revision(args: argparse.Namespace) -> int:
    try:
        result = _runtime_service(args).authorize_revision(
            args.task_id,
            authorized_action_ids=args.action_id,
            story_id=args.story_id,
        )
    except Exception as exc:
        return _runtime_failure(exc)
    _print_yaml(result)
    return 0


def command_runtime_submit_author_edit(args: argparse.Namespace) -> int:
    try:
        result = _runtime_service(args).submit_author_edit(
            args.task_id,
            command_id=args.command_id,
            expected_snapshot_token=args.expected_snapshot_token,
            base_artifact_id=args.base_artifact_id,
            base_draft_sha256=args.base_draft_sha256,
            edited_content=args.edited_content,
            story_id=args.story_id,
            timeline_id=args.timeline_id,
        )
    except Exception as exc:
        return _runtime_failure(exc)
    _print_yaml(result)
    return 0


def command_runtime_approve(args: argparse.Namespace) -> int:
    try:
        result = _runtime_service(args).approve(
            args.task_id,
            draft_sha256=args.draft_sha256,
            story_id=args.story_id,
        )
    except Exception as exc:
        return _runtime_failure(exc)
    _print_yaml(result)
    return 0


def _state_delta_from_args(args: argparse.Namespace) -> dict[str, object] | None:
    path_value = getattr(args, "state_delta_proposal", None)
    if not path_value:
        return None
    import yaml
    path = Path(path_value).resolve()
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("state delta proposal must be a YAML mapping")
    return value


def command_runtime_writeback_dry_run(args: argparse.Namespace) -> int:
    try:
        result = _runtime_service(args).writeback_dry_run(
            args.task_id,
            story_id=args.story_id,
            state_delta_proposal=_state_delta_from_args(args),
        )
    except Exception as exc:
        return _runtime_failure(exc)
    _print_yaml(result)
    return 0


def command_runtime_writeback(args: argparse.Namespace) -> int:
    try:
        result = _runtime_service(args).writeback(
            args.task_id,
            story_id=args.story_id,
            state_delta_proposal=_state_delta_from_args(args),
        )
    except Exception as exc:
        return _runtime_failure(exc)
    _print_yaml(result)
    return 0


def command_runtime_inspect(args: argparse.Namespace) -> int:
    try:
        result = _runtime_service(args).inspect(args.task_id, story_id=args.story_id)
    except Exception as exc:
        return _runtime_failure(exc)
    _print_yaml(result)
    return 0


def command_runtime_list(args: argparse.Namespace) -> int:
    try:
        result = _runtime_service(args).list(story_id=args.story, status=args.status)
    except Exception as exc:
        return _runtime_failure(exc)
    _print_yaml(result)
    return 0


def command_runtime_cancel(args: argparse.Namespace) -> int:
    try:
        result = _runtime_service(args).cancel(args.task_id, story_id=args.story_id)
    except Exception as exc:
        return _runtime_failure(exc)
    _print_yaml(result)
    return 0


def command_runtime_cleanup(args: argparse.Namespace) -> int:
    try:
        result = _runtime_service(args).cleanup(
            story_id=args.story,
            older_than_seconds=args.older_than_seconds,
            dry_run=not args.apply,
        )
    except Exception as exc:
        return _runtime_failure(exc)
    _print_yaml(result)
    return 0


def _generator_failure(exc: Exception) -> int:
    if isinstance(exc, GeneratorPipelineError):
        _print_yaml(exc.as_dict())
    else:
        _print_yaml({
            "generator_error": {
                "code": "GENERATOR_INPUT_INVALID",
                "stage": "generator",
                "message": str(exc),
                "task_id": None,
                "retryable": False,
                "source_ids": [],
                "details": {},
            }
        })
    return 1


def command_generator_spec_validate(args: argparse.Namespace) -> int:
    library, _ = _paths(args)
    try:
        result = validate_generator_specs(library, story_id=args.story_id)
    except (GeneratorPipelineError, OSError) as exc:
        return _generator_failure(exc)
    _print_yaml(result)
    return 0 if result["generator_spec_validation"]["valid"] else 1


def command_generator_spec_select(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = select_generator_specs(
            library,
            index_path,
            story_id=args.story_id,
            timeline_id=args.timeline_id,
            task_type=args.task_type,
            scene_types=args.scene_type,
        )
    except (GeneratorPipelineError, OSError) as exc:
        return _generator_failure(exc)
    _print_yaml(result.as_dict())
    return 0


def command_generator_inspect(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = inspect_generator(library, index_path, story_id=args.story_id)
    except (GeneratorPipelineError, OSError) as exc:
        return _generator_failure(exc)
    _print_yaml(result)
    return 0


def command_generator_validate_input(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = validate_generator_input_runtime(library, index_path, story_id=args.story_id)
    except (GeneratorPipelineError, OSError) as exc:
        return _generator_failure(exc)
    _print_yaml(result)
    return 0


def command_generator_validate_skeleton(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = validate_generator_skeleton_runtime(library, index_path, story_id=args.story_id)
    except (GeneratorPipelineError, OSError) as exc:
        return _generator_failure(exc)
    _print_yaml(result)
    return 0


def command_generator_validate_rendering(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = validate_generator_rendering_runtime(library, index_path, story_id=args.story_id)
    except (GeneratorPipelineError, OSError) as exc:
        return _generator_failure(exc)
    _print_yaml(result)
    return 0


def command_generator_run_skeleton(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = run_generator_skeleton_pipeline(
            library,
            index_path,
            story_id=args.story_id,
            executor=None,
            write_runtime=args.write_runtime,
        )
    except (GeneratorPipelineError, OSError) as exc:
        return _generator_failure(exc)
    _print_yaml(result if args.stdout else {
        "generator_skeleton_run": {
            "status": "passed",
            "runtime_path": result["generator_skeleton_result"].get("runtime_path"),
            "next_stage": result["generator_skeleton_result"].get("next_stage"),
            "stop_reason": result["generator_skeleton_result"].get("stop_reason"),
        }
    })
    return 0


def command_generator_run_rendering(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = run_generator_rendering_pipeline(
            library,
            index_path,
            story_id=args.story_id,
            executor=None,
            write_runtime=args.write_runtime,
        )
    except (GeneratorPipelineError, OSError) as exc:
        return _generator_failure(exc)
    _print_yaml(result if args.stdout else {
        "generator_rendering_run": {
            "status": "passed",
            "runtime_path": result["generator_rendering_result"].get("runtime_path"),
            "next_stage": result["generator_rendering_result"].get("next_stage"),
            "stop_reason": result["generator_rendering_result"].get("stop_reason"),
        }
    })
    return 0


def _audit_failure(exc: Exception) -> int:
    if isinstance(exc, AuditPipelineError):
        _print_yaml(exc.as_dict())
    else:
        _print_yaml({
            "audit_error": {
                "code": "AUDIT_EXECUTION_FAILED",
                "stage": "audit",
                "message": str(exc),
                "task_id": None,
                "retryable": False,
                "source_ids": [],
                "details": {},
            }
        })
    return 1


def command_audit_spec_validate(args: argparse.Namespace) -> int:
    library, _ = _paths(args)
    try:
        result = validate_audit_specs(library, story_id=args.story_id)
    except (AuditPipelineError, OSError) as exc:
        return _audit_failure(exc)
    _print_yaml(result)
    return 0 if result["audit_spec_validation"]["valid"] else 1


def command_audit_spec_select(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = select_audit_specs(
            library,
            index_path,
            story_id=args.story_id,
            timeline_id=args.timeline_id,
            task_type=args.task_type,
            scene_types=args.scene_type,
        )
    except (AuditPipelineError, OSError) as exc:
        return _audit_failure(exc)
    _print_yaml(result.as_dict())
    return 0


def command_audit_inspect(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = inspect_audit(library, index_path, story_id=args.story_id)
    except (AuditPipelineError, OSError) as exc:
        return _audit_failure(exc)
    _print_yaml(result)
    return 0


def command_audit_validate_input(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = validate_audit_input_runtime(library, index_path, story_id=args.story_id)
    except (AuditPipelineError, OSError) as exc:
        return _audit_failure(exc)
    _print_yaml(result)
    return 0


def command_audit_run(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = run_audit_pipeline(
            library,
            index_path,
            story_id=args.story_id,
            executor=None,
            write_runtime=args.write_runtime,
        )
    except (AuditPipelineError, OSError) as exc:
        return _audit_failure(exc)
    _print_yaml(result if args.stdout else {"audit_run": result["audit_result"]["audit_stage"]})
    return 0


def command_audit_validate_report(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = validate_audit_report_runtime(library, index_path, story_id=args.story_id)
    except (AuditPipelineError, OSError) as exc:
        return _audit_failure(exc)
    _print_yaml(result)
    return 0


def command_audit_build_revision_plan(args: argparse.Namespace) -> int:
    library, index_path = _paths(args)
    try:
        result = build_revision_plan_runtime(library, index_path, story_id=args.story_id)
    except (AuditPipelineError, OSError) as exc:
        return _audit_failure(exc)
    _print_yaml(result)
    return 0


def _add_outline_identity_arguments(parser: argparse.ArgumentParser, *, source_mode: bool) -> None:
    parser.add_argument("--story-id", required=not source_mode)
    parser.add_argument("--timeline-id", required=not source_mode)
    parser.add_argument("--volume", type=int)
    parser.add_argument("--chapter", type=int)
    parser.add_argument("--scene", type=int)


def _add_outline_source_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--level", choices=("series", "volume", "chapter", "scene"))
    parser.add_argument("--title")
    parser.add_argument("--outline-id")
    parser.add_argument("--version")
    parser.add_argument("--status", choices=("active", "draft", "deprecated", "archived"))


def _add_planning_request_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--story-id", required=True)
    parser.add_argument("--timeline-id", required=True)
    parser.add_argument("--arc")
    parser.add_argument("--volume", required=True, type=int)
    parser.add_argument("--chapter", required=True, type=int)
    parser.add_argument("--scene", type=int)
    parser.add_argument("--task-type", default="chapter_generation")
    parser.add_argument("--scene-type", action="append", default=[])
    parser.add_argument("--start-point", default="")
    parser.add_argument("--end-point", default="")
    parser.add_argument("--target-length", type=int)
    parser.add_argument("--output-mode", default="planning")
    parser.add_argument("--user-request", default="按当前大纲建立生成计划")


def _add_runtime_executor_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--workspace", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--model", help="override the centrally configured stage model")
    parser.add_argument("--reasoning-effort", choices=("low", "medium", "high", "xhigh", "max", "ultra"), help="override the centrally configured stage effort")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--codex-executable")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="小说生成 RAG 管理工具")
    parser.add_argument("--library", default=str(LIBRARY_ROOT), help="知识库根目录")
    parser.add_argument("--index", default=None, help=f"隔离索引目录（默认 {INDEX_ROOT}）")
    parser.add_argument(
        "--workspace-root",
        default=None,
        help="路径安全 authority；默认使用 library 的父目录",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate = subparsers.add_parser("validate", help="校验注册表、元数据和引用")
    validate.add_argument("--story", help="只加载指定小说与共享系统层；注册表结构仍全量校验")
    validate.set_defaults(func=command_validate)
    index = subparsers.add_parser("index", help="校验并重建检索索引")
    index.set_defaults(func=command_index)
    search = subparsers.add_parser("search", help="在指定作品和世界线中检索")
    search.add_argument("query")
    search.add_argument("--story", required=True)
    search.add_argument("--timeline", required=True)
    search.add_argument("--type", action="append", choices=sorted(__import__('novel_rag.config', fromlist=['DOCUMENT_TYPES']).DOCUMENT_TYPES))
    search.add_argument("--status", action="append", help="默认仅 active/canon；显式指定才检索其他状态")
    search.add_argument("--limit", type=int, default=6)
    search.add_argument("--no-shared", action="store_true", help="仅检索小说隔离索引，不注入共享系统层")
    search.set_defaults(func=command_search)
    list_stories = subparsers.add_parser("list-stories", help="列出已注册的隔离小说")
    list_stories.set_defaults(func=command_list_stories)
    create = subparsers.add_parser("create-story", help="创建新的小说隔离目录并继承共享系统模块")
    create.add_argument("story_id")
    create.add_argument("--title", required=True)
    create.add_argument("--timeline", default="main")
    create.add_argument("--timeline-name", default="主世界线")
    create.add_argument("--language", default="zh-CN")
    create.add_argument("--no-shared", action="store_true", help="不在 module-map 中继承共享系统模块")
    create.set_defaults(func=command_create_story)
    outline = subparsers.add_parser("outline", help="分层 Outline 的导入、校验、Stack 与解析")
    outline_commands = outline.add_subparsers(dest="outline_command", required=True)
    outline_import = outline_commands.add_parser("import", help="导入 YAML/Markdown/TXT Outline")
    outline_import.add_argument("sources", nargs="+")
    _add_outline_identity_arguments(outline_import, source_mode=True)
    _add_outline_source_arguments(outline_import)
    outline_import.add_argument("--dry-run", action="store_true")
    outline_import.add_argument("--replace", action="store_true")
    outline_import.add_argument("--new-version")
    outline_import.set_defaults(func=command_outline_import)
    outline_validate = outline_commands.add_parser("validate", help="只读校验源文件或已入库 Outline")
    outline_validate.add_argument("sources", nargs="*")
    _add_outline_identity_arguments(outline_validate, source_mode=True)
    _add_outline_source_arguments(outline_validate)
    outline_validate.set_defaults(func=command_outline_validate)
    outline_stack = outline_commands.add_parser("stack", help="按坐标精确读取 Outline Stack")
    _add_outline_identity_arguments(outline_stack, source_mode=False)
    outline_stack.set_defaults(func=command_outline_stack)
    outline_resolve = outline_commands.add_parser("resolve", help="编译 resolved_outline_contract")
    _add_outline_identity_arguments(outline_resolve, source_mode=False)
    outline_resolve.add_argument("--output", help="显式写入当前故事 runtime 下的相对路径")
    outline_resolve.add_argument("--dry-run", action="store_true", help="不写 runtime，仅输出合同")
    outline_resolve.set_defaults(func=command_outline_resolve)
    planning = subparsers.add_parser("planning", help="Outline → Ruler → Judgment 生成前规划")
    planning_commands = planning.add_subparsers(dest="planning_command", required=True)
    planning_inspect = planning_commands.add_parser("inspect", help="只读检查输入、模块与 runtime 目标")
    _add_planning_request_arguments(planning_inspect)
    planning_inspect.set_defaults(func=command_planning_inspect)
    planning_run = planning_commands.add_parser("run", help="执行至 generation_plan 并停在 Generator 前")
    _add_planning_request_arguments(planning_run)
    planning_run.add_argument("--stdout", action="store_true", help="输出完整结构化结果")
    planning_run.add_argument("--write-runtime", action="store_true", help="原子写入 story runtime/current-task")
    planning_run.add_argument("--dry-run", action="store_true", help="不调用 executor、不写 runtime")
    planning_run.set_defaults(func=command_planning_run)
    planning_validate = planning_commands.add_parser("validate", help="只读校验已有 planning runtime")
    planning_validate.add_argument("--story-id", required=True)
    planning_validate.set_defaults(func=command_planning_validate)
    generator_spec = subparsers.add_parser("generator-spec", help="Validate and select persistent Generator Specs")
    generator_spec_commands = generator_spec.add_subparsers(dest="generator_spec_command", required=True)
    generator_spec_validate = generator_spec_commands.add_parser("validate", help="Validate Generator Spec schema and versions")
    generator_spec_validate.add_argument("--story-id")
    generator_spec_validate.set_defaults(func=command_generator_spec_validate)
    generator_spec_select = generator_spec_commands.add_parser("select", help="Select exact active Generator Specs")
    generator_spec_select.add_argument("--story-id", required=True)
    generator_spec_select.add_argument("--timeline-id", required=True)
    generator_spec_select.add_argument("--task-type", default="chapter_generation")
    generator_spec_select.add_argument("--scene-type", action="append", default=[])
    generator_spec_select.set_defaults(func=command_generator_spec_select)
    generator = subparsers.add_parser("generator", help="Two-stage Generator runtime boundary")
    generator_commands = generator.add_subparsers(dest="generator_command", required=True)
    generator_inspect = generator_commands.add_parser("inspect", help="Read-only Generator handoff and module inspection")
    generator_inspect.add_argument("--story-id", required=True)
    generator_inspect.set_defaults(func=command_generator_inspect)
    generator_validate_input = generator_commands.add_parser("validate-input", help="Validate stored generator_input")
    generator_validate_input.add_argument("--story-id", required=True)
    generator_validate_input.set_defaults(func=command_generator_validate_input)
    generator_validate_skeleton = generator_commands.add_parser("validate-skeleton", help="Validate stored skeleton output")
    generator_validate_skeleton.add_argument("--story-id", required=True)
    generator_validate_skeleton.set_defaults(func=command_generator_validate_skeleton)
    generator_validate_rendering = generator_commands.add_parser("validate-rendering", help="Validate stored rendered output")
    generator_validate_rendering.add_argument("--story-id", required=True)
    generator_validate_rendering.set_defaults(func=command_generator_validate_rendering)
    generator_run_skeleton = generator_commands.add_parser("run-skeleton", help="Run Skeleton stage; no production fake backend")
    generator_run_skeleton.add_argument("--story-id", required=True)
    generator_run_skeleton.add_argument("--write-runtime", action="store_true")
    generator_run_skeleton.add_argument("--stdout", action="store_true")
    generator_run_skeleton.set_defaults(func=command_generator_run_skeleton)
    generator_run_rendering = generator_commands.add_parser("run-rendering", help="Run Rendering stage; no production fake backend")
    generator_run_rendering.add_argument("--story-id", required=True)
    generator_run_rendering.add_argument("--write-runtime", action="store_true")
    generator_run_rendering.add_argument("--stdout", action="store_true")
    generator_run_rendering.set_defaults(func=command_generator_run_rendering)
    audit_spec = subparsers.add_parser("audit-spec", help="Validate and select persistent Audit Specs")
    audit_spec_commands = audit_spec.add_subparsers(dest="audit_spec_command", required=True)
    audit_spec_validate = audit_spec_commands.add_parser("validate", help="Validate Audit Spec schema and versions")
    audit_spec_validate.add_argument("--story-id")
    audit_spec_validate.set_defaults(func=command_audit_spec_validate)
    audit_spec_select = audit_spec_commands.add_parser("select", help="Select exact active Audit Specs")
    audit_spec_select.add_argument("--story-id", required=True)
    audit_spec_select.add_argument("--timeline-id", required=True)
    audit_spec_select.add_argument("--task-type", default="chapter_generation")
    audit_spec_select.add_argument("--scene-type", action="append", default=[])
    audit_spec_select.set_defaults(func=command_audit_spec_select)
    audit = subparsers.add_parser("audit", help="Structured eight-dimension Audit boundary")
    audit_commands = audit.add_subparsers(dest="audit_command", required=True)
    audit_inspect = audit_commands.add_parser("inspect", help="Read-only Audit handoff and module inspection")
    audit_inspect.add_argument("--story-id", required=True)
    audit_inspect.set_defaults(func=command_audit_inspect)
    audit_validate_input = audit_commands.add_parser("validate-input", help="Validate stored audit_input")
    audit_validate_input.add_argument("--story-id", required=True)
    audit_validate_input.set_defaults(func=command_audit_validate_input)
    audit_run = audit_commands.add_parser("run", help="Run Audit; no production fake backend")
    audit_run.add_argument("--story-id", required=True)
    audit_run.add_argument("--write-runtime", action="store_true")
    audit_run.add_argument("--stdout", action="store_true")
    audit_run.set_defaults(func=command_audit_run)
    audit_validate_report = audit_commands.add_parser("validate-report", help="Validate stored structured audit report")
    audit_validate_report.add_argument("--story-id", required=True)
    audit_validate_report.set_defaults(func=command_audit_validate_report)
    audit_revision = audit_commands.add_parser("build-revision-plan", help="Build a plan-only revision plan from stored report")
    audit_revision.add_argument("--story-id", required=True)
    audit_revision.set_defaults(func=command_audit_build_revision_plan)
    runtime = subparsers.add_parser("runtime", help="Transactional Runtime Orchestrator")
    runtime_commands = runtime.add_subparsers(dest="runtime_command", required=True)
    runtime_start = runtime_commands.add_parser("start", help="Create and run a Runtime task to STOP_BEFORE_REVISION")
    _add_planning_request_arguments(runtime_start)
    _add_runtime_executor_arguments(runtime_start)
    runtime_start.add_argument("--task-id")
    runtime_start.add_argument("--run-id")
    runtime_start.set_defaults(func=command_runtime_start)
    for name, command, help_text in (
        ("resume", command_runtime_resume, "Resume from the latest validated checkpoint"),
        ("inspect", command_runtime_inspect, "Read-only task inspection"),
        ("cancel", command_runtime_cancel, "Cancel a non-terminal task"),
    ):
        child = runtime_commands.add_parser(name, help=help_text)
        child.add_argument("task_id")
        child.add_argument("--story-id")
        _add_runtime_executor_arguments(child)
        child.set_defaults(func=command)
    runtime_retry = runtime_commands.add_parser("retry", help="Retry the current failed stage")
    runtime_retry.add_argument("task_id")
    runtime_retry.add_argument("--stage", required=True, choices=tuple(STAGE_REGISTRY))
    runtime_retry.add_argument("--story-id")
    _add_runtime_executor_arguments(runtime_retry)
    runtime_retry.set_defaults(func=command_runtime_retry)
    runtime_authorize = runtime_commands.add_parser("authorize-revision", help="Authorize selected local revision actions and run one Reviser/Re-Audit round")
    runtime_authorize.add_argument("task_id")
    runtime_authorize.add_argument("--story-id")
    runtime_authorize.add_argument("--action-id", action="append", required=True)
    _add_runtime_executor_arguments(runtime_authorize)
    runtime_authorize.set_defaults(func=command_runtime_authorize_revision)
    runtime_author_edit = runtime_commands.add_parser("submit-author-edit", help="Submit author-edited content against the exact active draft")
    runtime_author_edit.add_argument("task_id")
    runtime_author_edit.add_argument("--story-id", required=True)
    runtime_author_edit.add_argument("--timeline-id", required=True)
    runtime_author_edit.add_argument("--command-id", required=True)
    runtime_author_edit.add_argument("--expected-snapshot-token", required=True)
    runtime_author_edit.add_argument("--base-artifact-id", required=True)
    runtime_author_edit.add_argument("--base-draft-sha256", required=True)
    runtime_author_edit.add_argument("--edited-content", required=True)
    _add_runtime_executor_arguments(runtime_author_edit)
    runtime_author_edit.set_defaults(func=command_runtime_submit_author_edit)
    runtime_approve = runtime_commands.add_parser("approve", help="Approve one exact audited active draft artifact hash")
    runtime_approve.add_argument("task_id")
    runtime_approve.add_argument("--story-id")
    runtime_approve.add_argument("--draft-sha256", required=True)
    _add_runtime_executor_arguments(runtime_approve)
    runtime_approve.set_defaults(func=command_runtime_approve)
    runtime_dry_run = runtime_commands.add_parser("writeback-dry-run", help="Prepare, preview, and validate a production writeback without mutation")
    runtime_dry_run.add_argument("task_id")
    runtime_dry_run.add_argument("--story-id")
    runtime_dry_run.add_argument("--state-delta-proposal")
    _add_runtime_executor_arguments(runtime_dry_run)
    runtime_dry_run.set_defaults(func=command_runtime_writeback_dry_run)
    runtime_writeback = runtime_commands.add_parser("writeback", help="Commit an approved and validated canonical writeback transaction")
    runtime_writeback.add_argument("task_id")
    runtime_writeback.add_argument("--story-id")
    runtime_writeback.add_argument("--state-delta-proposal")
    _add_runtime_executor_arguments(runtime_writeback)
    runtime_writeback.set_defaults(func=command_runtime_writeback)
    runtime_list = runtime_commands.add_parser("list", help="List Runtime tasks")
    runtime_list.add_argument("--story")
    runtime_list.add_argument("--status", choices=tuple(state.value for state in RuntimeState))
    _add_runtime_executor_arguments(runtime_list)
    runtime_list.set_defaults(func=command_runtime_list)
    runtime_cleanup = runtime_commands.add_parser("cleanup", help="Inspect or clean uncommitted Runtime temporaries")
    runtime_cleanup.add_argument("--story")
    runtime_cleanup.add_argument("--older-than-seconds", type=int)
    runtime_cleanup.add_argument("--apply", action="store_true", help="Apply temporary-file cleanup; default is dry-run")
    _add_runtime_executor_arguments(runtime_cleanup)
    runtime_cleanup.set_defaults(func=command_runtime_cleanup)
    return parser


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
