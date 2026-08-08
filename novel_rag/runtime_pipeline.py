from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Mapping

import yaml

from . import audit as audit_module
from . import generator as generator_module
from . import planning as planning_module
from . import revision as revision_module
from .drafts import build_approval_request, validate_approval_request
from .runtime import ArtifactPayload, RuntimeErrorCode, RuntimeOrchestratorError, RuntimeStageDriver, StageOutcome, resolve_active_draft_record


class ExistingPipelineRuntimeDriver(RuntimeStageDriver):
    """Thin scheduler adapter over the existing Pipeline APIs and validators.

    It deliberately owns no story semantics. Every pass/fail decision below is the
    return value (or exception) of the existing Planning/Generator/Audit validator.
    """

    def __init__(self, library_root: Path, index_root: Path, executor: Any) -> None:
        self.library_root = library_root.resolve()
        self.index_root = index_root.resolve()
        self.executor = executor

    def execute(
        self,
        stage_id: str,
        task: Mapping[str, Any],
        artifacts: Mapping[str, Mapping[str, Any]],
        attempt_root: Path,
    ) -> StageOutcome:
        before_records = len(getattr(self.executor, "records", []))
        try:
            outcome = {
                "ruler": self._ruler,
                "judgment": self._judgment,
                "generator_skeleton": self._skeleton,
                "generator_rendering": self._rendering,
                "audit": self._audit,
                "revision_plan": self._revision_plan,
                "revision_preparation": self._revision_preparation,
                "revision_execution": self._revision_execution,
                "reaudit": self._reaudit,
                "approval_gate": self._approval_gate,
                "audit_approval_gate": self._audit_approval_gate,
            }[stage_id](task, artifacts, attempt_root)
        except Exception as exc:
            raw = str(getattr(self.executor, "last_response_text", ""))
            if raw:
                (attempt_root / "driver-raw-response.txt").write_text(raw, encoding="utf-8")
            if isinstance(exc, RuntimeOrchestratorError):
                raise
            raise RuntimeOrchestratorError(
                RuntimeErrorCode.STAGE_FAILED,
                str(exc),
                stage=stage_id,
                task_id=str(task.get("task_id") or "") or None,
                retryable=bool(getattr(exc, "retryable", False)),
                source_ids=[str(value) for value in getattr(exc, "source_ids", [])],
                details={
                    "pipeline_error_code": getattr(exc, "code", None),
                    "pipeline_stage": getattr(exc, "stage", None),
                    "pipeline_details": copy.deepcopy(getattr(exc, "details", {})),
                    "exception_type": type(exc).__name__,
                },
            ) from exc
        records = getattr(self.executor, "records", [])[before_records:]
        executor_evidence = [record.as_dict() if hasattr(record, "as_dict") else copy.deepcopy(record) for record in records]
        return StageOutcome(
            artifacts=outcome.artifacts,
            validation=outcome.validation,
            raw_response={"last_response": str(getattr(self.executor, "last_response_text", "")), "calls": executor_evidence} if records else outcome.raw_response,
            parsed_response=outcome.parsed_response,
            canonicalized_response=outcome.canonicalized_response,
            executor={
                "backend": str(getattr(self.executor, "backend_name", type(self.executor).__name__)),
                "deterministic_test_backend": bool(getattr(self.executor, "is_test_backend", False)),
                "model": getattr(self.executor, "model", None),
                "reasoning_effort": getattr(self.executor, "reasoning_effort", None),
                "calls": executor_evidence,
            },
            subattempts=outcome.subattempts,
        )

    def _request(self, task: Mapping[str, Any]) -> dict[str, Any]:
        request = copy.deepcopy(dict(task.get("request", {})))
        request["request_id"] = str(task["task_id"])
        request["story_id"] = task["identity"]["story_id"]
        request["timeline_id"] = task["identity"]["timeline_id"]
        return request

    def _load(self, attempt_root: Path, artifact: Mapping[str, Any]) -> Any:
        task_root = attempt_root.parents[2]
        path = (task_root / str(artifact["path"])).resolve()
        path.relative_to(task_root.resolve())
        data = path.read_bytes()
        if path.suffix in {".yaml", ".yml"}:
            return yaml.safe_load(data.decode("utf-8"))
        if path.suffix == ".json":
            return json.loads(data.decode("utf-8"))
        return data.decode("utf-8")

    def _value(self, artifacts: Mapping[str, Mapping[str, Any]], name: str, attempt_root: Path) -> Any:
        return self._load(attempt_root, artifacts[name])

    def _record_by_id(self, task: Mapping[str, Any], artifact_id: str) -> Mapping[str, Any]:
        for row in task.get("artifacts", []):
            if isinstance(row, Mapping) and str(row.get("artifact_id")) == artifact_id:
                return row
        raise RuntimeOrchestratorError(RuntimeErrorCode.ARTIFACT_MISSING, "draft lineage artifact is missing", task_id=str(task.get("task_id") or ""), source_ids=[artifact_id])

    def _active(self, task: Mapping[str, Any], attempt_root: Path) -> tuple[Mapping[str, Any], Mapping[str, Any], str]:
        record = resolve_active_draft_record({"runtime_task": task})
        reference = task["active_draft"]
        return reference, record, str(self._load(attempt_root, record))

    def _handoff(self, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> generator_module.GeneratorPlanningHandoff:
        return generator_module.GeneratorPlanningHandoff(
            root=attempt_root.parents[2],
            request=self._request(task),
            resolved_outline_contract=self._value(artifacts, "resolved_outline_contract", attempt_root),
            execution_contract=self._value(artifacts, "execution_contract", attempt_root),
            writing_context=self._value(artifacts, "writing_context", attempt_root),
            generation_plan=self._value(artifacts, "generation_plan", attempt_root),
            planning_validation=self._value(artifacts, "planning_validation", attempt_root),
        )

    def _guard(self, before: planning_module.PersistentStateSnapshot, task: Mapping[str, Any], stage: str) -> None:
        after = planning_module.snapshot_persistent_state(self.library_root, self.index_root, str(task["identity"]["story_id"]))
        if before.digest != after.digest:
            raise RuntimeOrchestratorError(
                RuntimeErrorCode.WORKSPACE_VIOLATION,
                "registered Pipeline stage modified production data or indexes",
                stage=stage,
                task_id=str(task["task_id"]),
                details={"before": before.digest, "after": after.digest},
            )

    def _ruler(self, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        request = self._request(task)
        story_id = str(request["story_id"])
        before = planning_module.snapshot_persistent_state(self.library_root, self.index_root, story_id)
        preparation = planning_module.prepare_outline_for_planning(self.library_root, self.index_root, request)
        if "outline_binding" in request:
            binding = request.get("outline_binding")
            stale_details: dict[str, Any] = {}
            if not isinstance(binding, Mapping):
                stale_details["binding"] = "outline_binding must be a mapping"
            else:
                expected_target = {"volume": request.get("volume"), "chapter": request.get("chapter"), "scene": request.get("scene")}
                target = binding.get("target")
                if (
                    not isinstance(target, Mapping)
                    or set(target) != set(expected_target)
                    or any(target.get(key) != value for key, value in expected_target.items())
                ):
                    stale_details["target"] = {"expected": expected_target, "bound": copy.deepcopy(target)}
                current_sources = list(preparation.stack.sources)
                bound_sources = binding.get("documents")
                if preparation.stack.missing_levels:
                    stale_details["missing_levels"] = list(preparation.stack.missing_levels)
                if not isinstance(bound_sources, list) or len(bound_sources) != len(current_sources):
                    stale_details["sources"] = {
                        "expected_count": len(current_sources),
                        "bound_count": len(bound_sources) if isinstance(bound_sources, list) else None,
                    }
                elif not stale_details.get("missing_levels"):
                    mismatches: list[dict[str, Any]] = []
                    for index, (current, bound) in enumerate(zip(current_sources, bound_sources)):
                        expected_source = {
                            "level": current.get("outline_level"),
                            "document_id": current.get("document_id"),
                            "document_key": current.get("document_key"),
                            "version": str(current.get("version", "")),
                            "document_sha256": current.get("document_sha256"),
                        }
                        actual_source = {
                            key: (str(bound.get(key, "")) if key == "version" else bound.get(key))
                            for key in expected_source
                        } if isinstance(bound, Mapping) else None
                        if actual_source != expected_source:
                            mismatches.append({"index": index, "expected": expected_source, "bound": copy.deepcopy(bound)})
                    if mismatches:
                        stale_details["source_mismatches"] = mismatches
            if stale_details:
                raise planning_module.PlanningPipelineError(
                    "OUTLINE_BINDING_STALE",
                    "outline_binding",
                    "persisted Outline binding does not match the current authoritative Outline",
                    details=stale_details,
                )
        ruler_modules = planning_module.select_active_modules(
            self.library_root, story_id=story_id, timeline_id=str(request["timeline_id"]), module_type="rule"
        )
        style_modules = planning_module.select_active_modules(
            self.library_root, story_id=story_id, timeline_id=str(request["timeline_id"]), module_type="style_audit"
        )
        retrieved = planning_module.retrieve_planning_context(self.library_root, self.index_root, preparation)
        ruler_input = planning_module.build_ruler_input(preparation, retrieved, ruler_modules, style_modules)
        contract = planning_module.run_ruler_stage(self.executor, ruler_modules, ruler_input)
        validation = planning_module.validate_execution_contract(contract, request, preparation.resolved_outline_contract)
        writing = planning_module.build_writing_context(request, contract, retrieved)
        judgment_modules = planning_module.select_active_modules(
            self.library_root, story_id=story_id, timeline_id=str(request["timeline_id"]), module_type="judgment_spec"
        )
        judgment_input = planning_module.build_judgment_input(
            request, contract, writing, preparation.resolved_outline_contract, judgment_modules
        )
        self._guard(before, task, "ruler")
        rows = {
            "planning_request": request,
            "outline_stack": preparation.stack_value,
            "resolved_outline_contract": preparation.resolved_outline_contract,
            "retrieved_context": retrieved["retrieved_context"],
            "ruler_input": ruler_input["ruler_input"],
            "execution_contract": contract,
            "execution_contract_validation": validation,
            "writing_context": writing["writing_context"],
            "judgment_input": judgment_input["judgment_input"],
        }
        return StageOutcome(rows, validation, parsed_response=contract, canonicalized_response=contract)

    def _judgment(self, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        request = self._request(task)
        story_id = str(request["story_id"])
        before = planning_module.snapshot_persistent_state(self.library_root, self.index_root, story_id)
        contract = self._value(artifacts, "execution_contract", attempt_root)
        resolved = self._value(artifacts, "resolved_outline_contract", attempt_root)
        judgment_input = self._value(artifacts, "judgment_input", attempt_root)
        execution_validation = self._value(artifacts, "execution_contract_validation", attempt_root)
        modules = planning_module.select_active_modules(
            self.library_root, story_id=story_id, timeline_id=str(request["timeline_id"]), module_type="judgment_spec"
        )
        plan = planning_module.run_judgment_stage(
            self.executor,
            modules,
            {"judgment_input": judgment_input},
            execution_contract=contract,
            resolved_outline_contract=resolved,
            task_id=str(task["task_id"]),
            artifacts_root=attempt_root / "judgment-evidence",
        )
        validation = planning_module.validate_generation_plan(plan, contract, resolved)
        self._guard(before, task, "judgment")
        persistent = planning_module.snapshot_persistent_state(self.library_root, self.index_root, story_id).as_dict()
        planning_validation = {
            "status": "passed",
            "execution_contract": execution_validation,
            "generation_plan": validation,
            "persistent_state_after": persistent,
            "next_stage": "generator",
            "generator_executed": False,
            "stop_reason": "STOP_BEFORE_GENERATOR",
        }
        return StageOutcome(
            {"generation_plan": plan, "generation_plan_validation": validation, "planning_validation": planning_validation},
            validation,
            parsed_response=plan,
            canonicalized_response=plan,
        )

    def _skeleton(self, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        handoff = self._handoff(task, artifacts, attempt_root)
        story_id = str(handoff.request["story_id"])
        before = planning_module.snapshot_persistent_state(self.library_root, self.index_root, story_id)
        modules, styles = generator_module._select_generator_context(self.library_root, self.index_root, handoff)
        wrapper = generator_module.build_generator_input(handoff, modules, styles)
        generator_input = wrapper["generator_input"]
        generator_module.validate_generator_input(generator_input, handoff=handoff)
        raw_holder: dict[str, Any] = {}
        output = generator_module.run_skeleton_stage(
            self.executor, modules, wrapper,
            raw_capture=lambda raw, text: raw_holder.update({"raw": copy.deepcopy(raw), "text": text}),
        )
        output, repair = generator_module._prepare_stage_coverage(
            self.library_root,
            story_id=story_id,
            generator_input=generator_input,
            generator_modules=modules,
            stage_output=output,
            stage="skeleton",
            executor=self.executor,
            attempt_root=attempt_root,
        )
        validation = generator_module.validate_skeleton(generator_input, output)
        self._guard(before, task, "generator_skeleton")
        return StageOutcome(
            {
                "generator_input": generator_input,
                "skeleton_draft": ArtifactPayload(str(output.get("content", "")), ".md"),
                "skeleton_output": output,
                "draft_coverage_skeleton": {"draft_coverage": output.get("draft_coverage"), "coverage_repair": repair},
                "skeleton_validation": validation,
            },
            validation,
            raw_response=raw_holder or None,
            parsed_response=output,
            canonicalized_response=output,
            subattempts={"skeleton_coverage_repair": 1 if repair.get("attempted") else 0},
        )

    def _rendering(self, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        handoff = self._handoff(task, artifacts, attempt_root)
        story_id = str(handoff.request["story_id"])
        before = planning_module.snapshot_persistent_state(self.library_root, self.index_root, story_id)
        modules, _ = generator_module._select_generator_context(self.library_root, self.index_root, handoff)
        generator_input = self._value(artifacts, "generator_input", attempt_root)
        skeleton = self._value(artifacts, "skeleton_output", attempt_root)
        skeleton_validation = self._value(artifacts, "skeleton_validation", attempt_root)
        raw_holder: dict[str, Any] = {}
        output = generator_module.run_rendering_stage(
            self.executor, modules, {"generator_input": generator_input}, skeleton, skeleton_validation,
            raw_capture=lambda raw, text: raw_holder.update({"raw": copy.deepcopy(raw), "text": text}),
        )
        output, repair = generator_module._prepare_stage_coverage(
            self.library_root,
            story_id=story_id,
            generator_input=generator_input,
            generator_modules=modules,
            stage_output=output,
            stage="rendering",
            executor=self.executor,
            attempt_root=attempt_root,
            skeleton_coverage=skeleton_validation["coverage"],
        )
        validation = generator_module.validate_rendering(generator_input, skeleton, skeleton_validation, output)
        self._guard(before, task, "generator_rendering")
        return StageOutcome(
            {
                "rendered_draft": ArtifactPayload(str(output.get("content", "")), ".md"),
                "rendering_output": output,
                "draft_coverage_rendering": {"draft_coverage": output.get("draft_coverage"), "coverage_repair": repair},
                "rendering_validation": validation,
            },
            validation,
            raw_response=raw_holder or None,
            parsed_response=output,
            canonicalized_response=output,
            subattempts={"rendering_coverage_repair": 1 if repair.get("attempted") else 0},
        )

    def _audit(self, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        handoff = self._handoff(task, artifacts, attempt_root)
        story_id = str(handoff.request["story_id"])
        before = planning_module.snapshot_persistent_state(self.library_root, self.index_root, story_id)
        audit_specs, styles = audit_module._select_audit_context(self.library_root, self.index_root, handoff)
        generator_input = self._value(artifacts, "generator_input", attempt_root)
        skeleton = self._value(artifacts, "skeleton_output", attempt_root)
        rendering = copy.deepcopy(self._value(artifacts, "rendering_output", attempt_root))
        active_reference, active_record, active_content = self._active(task, attempt_root)
        rendering["content"] = active_content
        generator_validations = {
            "skeleton": self._value(artifacts, "skeleton_validation", attempt_root),
            "rendering": self._value(artifacts, "rendering_validation", attempt_root),
            "stage": {
                "task_id": str(task["task_id"]),
                "status": "passed",
                "next_stage": "audit",
                "audit_executed": False,
                "stop_reason": "STOP_BEFORE_AUDIT",
            },
        }
        wrapper = audit_module.build_audit_input(
            handoff, audit_specs, styles, generator_input, skeleton, rendering, generator_validations,
            audit_run_id=f"audit-{task['run_id']}-{int(task.get('attempts', {}).get('audit', 0)):02d}",
            draft_provenance={
                "producer": active_reference["producer"],
                "artifact_id": active_record["artifact_id"],
                "artifact_type": active_record["artifact_type"],
                "sha256": active_record["sha256"],
            },
        )
        audit_input = wrapper["audit_input"]
        input_validation = audit_module.validate_audit_input(audit_input, handoff=handoff, audit_modules=audit_specs, style_modules=styles)
        report = audit_module.run_audit(self.executor, audit_specs, wrapper)
        validation = audit_module.validate_audit_report(report, audit_input, audit_specs)
        self._guard(before, task, "audit")
        return StageOutcome(
            {"audit_input": audit_input, "audit_input_validation": input_validation, "audit_report": report, "audit_report_validation": validation},
            validation,
            parsed_response=report,
            canonicalized_response=report,
        )

    def _revision_plan(self, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        audit_input = self._value(artifacts, "audit_input", attempt_root)
        report = self._value(artifacts, "audit_report", attempt_root)
        wrapper = audit_module.build_revision_plan(report, audit_input)
        plan = wrapper["revision_plan"]
        validation = audit_module.validate_revision_plan(plan, report, audit_input)
        return StageOutcome(
            {"revision_plan": plan, "revision_plan_validation": validation},
            validation,
            parsed_response=plan,
            canonicalized_response=plan,
        )

    def _revision_preparation(self, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        story_id = str(task["identity"]["story_id"])
        before = planning_module.snapshot_persistent_state(self.library_root, self.index_root, story_id)
        _, active_record, rendered_draft = self._active(task, attempt_root)
        audit_report = self._value(artifacts, "audit_report", attempt_root)
        revision_plan = self._value(artifacts, "revision_plan", attempt_root)
        authorization = self._value(artifacts, "revision_authorization", attempt_root)
        execution_contract = self._value(artifacts, "execution_contract", attempt_root)
        generation_plan = self._value(artifacts, "generation_plan", attempt_root)
        writing_context = self._value(artifacts, "writing_context", attempt_root)
        contract = revision_module.prepare_revision_execution(
            task_id=str(task["task_id"]),
            identity=task["identity"],
            rendered_draft=rendered_draft,
            rendered_draft_sha256=str(active_record["sha256"]),
            audit_report=audit_report,
            revision_plan=revision_plan,
            revision_plan_sha256=str(artifacts["revision_plan"]["sha256"]),
            authorization=authorization,
            execution_contract=execution_contract,
            generation_plan=generation_plan,
            writing_context=writing_context,
        )
        validation = revision_module.validate_revision_execution_contract(contract, rendered_draft=rendered_draft, authorization=authorization)
        self._guard(before, task, "revision_preparation")
        return StageOutcome(
            {"revision_execution_contract": contract},
            validation,
            parsed_response=contract,
            canonicalized_response=contract,
        )

    def _revision_execution(self, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        story_id = str(task["identity"]["story_id"])
        before = planning_module.snapshot_persistent_state(self.library_root, self.index_root, story_id)
        _, _, rendered_draft = self._active(task, attempt_root)
        contract = self._value(artifacts, "revision_execution_contract", attempt_root)
        authorization = self._value(artifacts, "revision_authorization", attempt_root)
        revision_plan = self._value(artifacts, "revision_plan", attempt_root)
        audit_report = self._value(artifacts, "audit_report", attempt_root)
        execution_contract = self._value(artifacts, "execution_contract", attempt_root)
        generation_plan = self._value(artifacts, "generation_plan", attempt_root)
        raw_rows: list[Any] = []
        result = revision_module.run_revision_execution(
            self.executor,
            contract=contract,
            rendered_draft=rendered_draft,
            authorization=authorization,
            revision_plan=revision_plan,
            audit_report=audit_report,
            execution_contract=execution_contract,
            generation_plan=generation_plan,
            raw_capture=lambda raw: raw_rows.append(copy.deepcopy(raw)),
        )
        validation = result["revision_validation"]
        self._guard(before, task, "revision_execution")
        return StageOutcome(
            {
                "revised_draft": ArtifactPayload(result["revised_draft"], ".md"),
                "revision_execution_report": result["revision_execution_report"],
                "revision_diff": result["revision_diff"],
                "revision_validation": validation,
            },
            validation,
            raw_response={"action_results": raw_rows},
            parsed_response=result["action_results"],
            canonicalized_response=result["action_results"],
        )

    def _reaudit(self, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        story_id = str(task["identity"]["story_id"])
        before = planning_module.snapshot_persistent_state(self.library_root, self.index_root, story_id)
        audit_input = self._value(artifacts, "audit_input", attempt_root)
        active_reference, _, revised_content = self._active(task, attempt_root)
        base_id = str(active_reference.get("base_artifact_id") or "")
        base_record = self._record_by_id(task, base_id)
        reaudit_input = revision_module.build_reaudit_input(
            task_id=str(task["task_id"]),
            original_rendered_draft=str(self._load(attempt_root, base_record)),
            revised_draft=revised_content,
            revision_diff=self._value(artifacts, "revision_diff", attempt_root),
            original_audit_report=self._value(artifacts, "audit_report", attempt_root),
            revision_plan=self._value(artifacts, "revision_plan", attempt_root),
            revision_execution_report=self._value(artifacts, "revision_execution_report", attempt_root),
            execution_contract=self._value(artifacts, "execution_contract", attempt_root),
            generation_plan=self._value(artifacts, "generation_plan", attempt_root),
            active_audit_specs=(
                audit_input.get("audit_modules")
                or audit_input.get("selected_audit_specs")
                or audit_input.get("policy")
                or {}
            ) if isinstance(audit_input, Mapping) else {},
        )
        raw_holder: dict[str, Any] = {}
        report = revision_module.run_reaudit(self.executor, reaudit_input, raw_capture=lambda raw: raw_holder.update({"raw": copy.deepcopy(raw)}))
        validation = revision_module.validate_reaudit_report(report, reaudit_input)
        self._guard(before, task, "reaudit")
        return StageOutcome(
            {"reaudit_input": reaudit_input, "reaudit_report": report, "reaudit_validation": validation},
            validation,
            raw_response=raw_holder or None,
            parsed_response=report,
            canonicalized_response=report,
        )

    def _approval_gate(self, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        active_reference, _, _ = self._active(task, attempt_root)
        release_validation = self._value(artifacts, "reaudit_validation", attempt_root)
        request = build_approval_request(
            task_id=str(task["task_id"]), active_draft=active_reference,
            release_evidence={
                "kind": "reaudit", "artifact_id": artifacts["reaudit_report"]["artifact_id"],
                "sha256": artifacts["reaudit_report"]["sha256"], "release_allowed": release_validation.get("release_allowed") is True,
            },
            supporting_artifact_ids=[artifacts[name]["artifact_id"] for name in ("revision_plan", "revision_diff", "revision_execution_report", "reaudit_validation")],
        )
        validation = validate_approval_request(request, task_id=str(task["task_id"]), active_draft=active_reference)
        return StageOutcome(
            {"approval_request": request},
            validation,
            parsed_response=request,
            canonicalized_response=request,
        )

    def _audit_approval_gate(self, task: Mapping[str, Any], artifacts: Mapping[str, Mapping[str, Any]], attempt_root: Path) -> StageOutcome:
        active_reference, _, _ = self._active(task, attempt_root)
        release_validation = self._value(artifacts, "audit_report_validation", attempt_root)
        request = build_approval_request(
            task_id=str(task["task_id"]), active_draft=active_reference,
            release_evidence={
                "kind": "full_audit", "artifact_id": artifacts["audit_report"]["artifact_id"],
                "sha256": artifacts["audit_report"]["sha256"], "release_allowed": release_validation.get("release_allowed") is True,
            },
            supporting_artifact_ids=[artifacts["audit_report_validation"]["artifact_id"]],
        )
        validation = validate_approval_request(request, task_id=str(task["task_id"]), active_draft=active_reference)
        return StageOutcome({"approval_request": request}, validation, parsed_response=request, canonicalized_response=request)
