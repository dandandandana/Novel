from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any, Mapping

import yaml

from .audit import AuditExecutorFailure, render_audit_prompt_contract
from .generator import GeneratorExecutorFailure
from .generator_coverage import COVERAGE_CONTRACT_VERSION, render_coverage_prompt_contract
from .judgment_contract import JUDGMENT_CONTRACT_VERSION, render_prompt_contract
from .planning import PlanningExecutorFailure
from .revision import RevisionPipelineError, render_revision_prompt_contract


REAL_CODEX_STAGES = (
    "ruler",
    "judgment",
    "judgment_output_repair",
    "generator_skeleton",
    "generator_skeleton_coverage_repair",
    "generator_rendering",
    "generator_rendering_coverage_repair",
    "audit",
    "reviser",
    "reaudit",
    "state_delta_extraction",
)


@dataclass(frozen=True, slots=True)
class CodexStageProfile:
    """One centrally-bound logical profile for a semantic stage."""

    logical_profile: str
    model: str | None
    reasoning_effort: str

    def as_dict(self) -> dict[str, str | None]:
        return {
            "logical_profile": self.logical_profile,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
        }


# Keep SKU selection in one place.  Callers use logical profiles; only this
# binding knows which Codex model and effort each profile uses.
CODEX_PROFILE_CONFIG = MappingProxyType({
    "deep": CodexStageProfile("deep", "gpt-5.6-sol", "high"),
    "balanced": CodexStageProfile("balanced", "gpt-5.6-sol", "medium"),
    "fast": CodexStageProfile("fast", "gpt-5.6-sol", "low"),
    "none": CodexStageProfile("none", None, "none"),
})

WRITING_STAGE_PROFILES = MappingProxyType({
    "ruler": "deep",
    "judgment": "deep",
    "judgment_output_repair": "deep",
    "generator_skeleton": "balanced",
    "generator_skeleton_coverage_repair": "balanced",
    "generator_rendering": "deep",
    "generator_rendering_coverage_repair": "deep",
    "audit": "deep",
    # The current executor stage may contain character changes; keep the
    # undifferentiated path deep until Runtime supplies a narrower reviser ID.
    "reviser": "deep",
    "cosmetic_reviser": "fast",
    "character_reviser": "deep",
    "reaudit": "deep",
    "state_delta": "deep",
    "state_delta_extraction": "deep",
    # Runtime-owned stages never need a model invocation.
    "revision_plan": "none",
    "revision_preparation": "none",
    "approval_gate": "none",
    "audit_approval_gate": "none",
    "author_edit_submission": "none",
    "writeback_preparation": "none",
    "writeback_validation": "none",
    "writeback_commit": "none",
    "writeback_rollback": "none",
})


def resolve_writing_stage_profile(stage_id: str) -> CodexStageProfile:
    """Resolve a stage ID to its centrally configured logical profile."""

    try:
        logical_profile = WRITING_STAGE_PROFILES[str(stage_id)]
        return CODEX_PROFILE_CONFIG[logical_profile]
    except KeyError as exc:
        raise ValueError(f"unknown writing stage profile: {stage_id}") from exc


@dataclass(frozen=True)
class CodexCallRecord:
    call_id: str
    stage: str
    started_at: str
    finished_at: str
    duration_seconds: float
    exit_code: int
    response_sha256: str | None
    artifact_root: str
    logical_profile: str | None = None
    model: str | None = None
    reasoning_effort: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "call_id": self.call_id,
            "stage": self.stage,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": round(self.duration_seconds, 3),
            "exit_code": self.exit_code,
            "response_sha256": self.response_sha256,
            "artifact_root": self.artifact_root,
            "logical_profile": self.logical_profile,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
        }


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _resolve_codex_executable(explicit: str | None = None) -> str:
    if explicit:
        candidate = Path(explicit).resolve()
        if not candidate.is_file():
            raise FileNotFoundError(f"Codex executable does not exist: {candidate}")
        return str(candidate)
    names = ("codex.cmd", "codex.exe", "codex") if os.name == "nt" else ("codex",)
    for name in names:
        value = shutil.which(name)
        if value:
            return value
    raise FileNotFoundError("codex executable was not found on PATH")


def _json_schema(output_schema: Mapping[str, object]) -> dict[str, Any]:
    transport_schema = output_schema.get("transport_schema")
    if isinstance(transport_schema, Mapping):
        return copy_json(transport_schema)
    if output_schema.get("type") == "object" and isinstance(output_schema.get("properties"), Mapping):
        schema = {
            key: value for key, value in dict(output_schema).items()
            if key not in {"stage", "root", "required_sections"}
        }
        return copy_json(schema)
    root = str(output_schema.get("root", ""))
    if not root:
        raise ValueError("executor output schema has no root")
    required_sections = [str(value) for value in output_schema.get("required_sections", [])]
    return {
        "type": "object",
        "required": [root],
        "additionalProperties": False,
        "properties": {
            root: {
                "type": "object",
                "required": required_sections,
                "properties": {section: {} for section in required_sections},
                "additionalProperties": True,
            }
        },
    }


def copy_json(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _stage_contract(stage: str, output_schema: Mapping[str, object]) -> str:
    root = str(output_schema.get("root") or {
        "generator_skeleton": "skeleton_output",
        "generator_rendering": "rendering_output",
        "generator_skeleton_coverage_repair": "draft_coverage",
        "generator_rendering_coverage_repair": "draft_coverage",
        "audit": "audit_report",
    }.get(stage, ""))
    required_sections = [str(value) for value in output_schema.get("required_sections", [])]
    if not required_sections and isinstance(output_schema.get("properties"), Mapping):
        root_schema = output_schema["properties"].get(root, {})  # type: ignore[index]
        if isinstance(root_schema, Mapping):
            required_sections = [str(value) for value in root_schema.get("required", [])]
    required_text = ", ".join(required_sections) or "all sections required by the repository validator"
    common = f"""
Return exactly one JSON object with the single top-level key `{root}`. Do not use Markdown fences.
The `{root}` value must be an object and must contain at least these sections: {required_text}.
Treat every provided source marker as provenance only: never copy a `*-MARKER-E2E-*` token into novel prose.
Do not invent major reversals, deaths, betrayals, faction changes, abilities, memories, symbols, or relationship outcomes.
Never include hidden reasoning, chain-of-thought, tool logs, workflow narration, or transport metadata.
All IDs and source traces must be copied from the payload; do not fabricate source IDs when a real one exists.
You may inspect the read-only repository validators and protocol tests to confirm field names, but the semantic
decisions and prose must be produced from this payload rather than copied from a deterministic fixture answer.
""".strip()
    if stage == "ruler":
        return common + """

Build an execution_contract that is a lossless adjudication of ruler_input.outline_contract.
Identity/task fields must exactly match task_scope. Bind resolved_contract_id, all stack sources, all inherited
constraint IDs, every chapter node ID and full chapter node. inherited_constraint_ids must contain
exactly the constraint_id values declared by the resolved contract, and nothing else: never include
node_id values, document hashes, or source_trace markers. Give every chapter node exactly one coverage row
with outline_node_id, ruler_disposition, and nonempty source_trace. Copy all execution list fields from the
resolved contract, especially must_not_happen and forbidden_reveals. Keep blocking_unknowns empty unless the
payload truly cannot be adjudicated. Set continuity_limits and downstream_requirements so generation stops before
Generator. The resolved contract is the only Outline authority.

The binding transport shape is mandatory and exact:
`outline_binding` = {resolved_contract_id, stack_sources, inherited_constraint_ids, chapter_node_ids,
chapter_nodes, coverage, hard_override_ids}. Put the ten coverage rows only in `outline_binding.coverage`.
Do not rename this object to source_resolution, outline_node_coverage, node_binding, or any other key.
`source_resolution` is a separate object containing accepted_sources and excluded_sources; it must not absorb
the binding fields. At the root, emit every validator list: must_happen, must_preserve, must_not_happen,
forbidden_reveals, canon_limits, character_limits, active_generation_rules, active_style_rules,
allowed_inventions, unresolved_but_nonblocking, blocking_unknowns, exception_permissions, and authority_notes.
Inspect validate_execution_contract before finalizing the JSON.
"""
    if stage == "judgment":
        return common + """

Build a generation_plan with complete one-to-one outline_coverage for every chapter node in execution_contract.
Every coverage row must include outline_node_id, source_order, source_text, disposition, plan_scene_id,
plan_node_ids, merge_target, importance, treatment, required_effect, judgment_basis, and nonempty source_trace.
For this stage, the common provenance instruction applies only at schema-authorized paths. Keep source_trace only in
outline_coverage.nodes[] coverage rows. Never add source_trace to scenes[].nodes[] plan nodes.
Every plan node must include all validator-required fields and preserve source_event_id. Use at least two importance
levels and two treatments. Node 8 is the relationship core and must be S or the uniquely highest-priority A.
Node 7 must have controlled information_release without revealing the final plan. Merge or compress at least one
low-value transition. Scene outlines are runtime-only. Keep all ten source nodes represented even when merged.
""" + "\n\n" + render_prompt_contract()
    if stage == "judgment_output_repair":
        return common + """

This is the single allowed Judgment output-contract repair, not a new Judgment. Use repair_input.canonical_attempt_01
as the semantic authority and repair_input.validation_errors as the complete edit allow-list. Preserve chapter_core,
scene count and order, node count and order, node 7 information release, node 8 priority, merge/compression mappings,
relative weights, protected elements, forbidden reveals, budgets, and all valid content. Never delete a node or
silently remove an unknown field. Only correct reported paths and canonical wrapper/count fields. Return the same
generation_plan root contract; do not return prose or a repair_result wrapper.
""" + "\n\n" + render_prompt_contract()
    if stage == "generator_skeleton":
        return common + """

Generate a low-rhetoric Chinese skeleton from generator_input only. Follow plan order and every node budget.
Return draft_metadata exactly bound to the input metadata and hashes requested by the protocol. Coverage must have
one row per plan node, with exact Python character offsets into `content`; merged nodes may share the same span,
C/omit nodes have no prose. Each row must preserve source IDs, importance, treatment, budget, authorization,
status, actual_size, deviations, and source_trace. Keep B transitions short. Expand node 8 through action,
hesitation, dialogue, response, and immediate consequence. Limit node 7 to currently necessary information.
Declarations and factual_events must truthfully describe the draft. Use local computation if needed to verify spans.
Do not return a naked coverage list. `draft_coverage` must be the exact authoritative mapping supplied below,
including contract/version/identity/hash fields and the ordered `nodes` list.
"""
    if stage == "state_delta_extraction":
        return common + """

Extract only changes explicitly evidenced by the approved final prose. Return a proposal, never a production
mutation. Evidence spans and hashes must be copied exactly from the payload's approved evidence candidates.
Do not treat plans, audit findings, character thoughts, hints, or uncertainty as objective events. Do not infer
death, knowledge, relationship, faction, inventory, or world-state changes. Use no_change or an empty group when
the prose does not explicitly support a mutation. Every proposed operation must retain the provided exact target,
expected-before hash/value, after image schema, required/review flags, and story/timeline identity.
"""
    if stage == "generator_skeleton_coverage_repair":
        return common + """

This is the single allowed Skeleton coverage-only repair. Return only the `draft_coverage` root. Do not return
draft_metadata, content, prose, declarations, factual_events, or a repair wrapper. The immutable draft and validated
generation_plan are authorities. Fix only the structured coverage errors listed in coverage_repair_input. Never
change node order, importance, treatment, merge_with, authorization, or plan facts. Map only spans already present
in immutable_draft. If a required effect is absent, use status=missing_in_draft with no span; never invent prose.
"""
    if stage == "generator_rendering":
        return common + """

Render only from the validated skeleton and generator_input. Preserve factual_events, node order, merge groups,
coverage, decisions, knowledge, abilities, and relationship result. Strengthen S and only explicitly authorized A;
do not expand B or return C. Node 8 needs natural Chinese dialogue, action, pauses, and consequence. Node 7 remains
clear but incomplete about the final plan. Return exact Python character spans, coverage budgets, truthful
declarations, and draft_metadata.based_on_skeleton. Do not expose workflow language.
"""
    if stage == "generator_rendering_coverage_repair":
        return common + """

This is the single allowed Rendering coverage-only repair. Return only the `draft_coverage` root. Do not alter or
return rendered prose. Preserve Skeleton node identity/disposition, importance, treatment, merge_with and
authorization. Only correct spans, sizes and structural coverage fields against the immutable rendered draft.
If a required effect is absent, report status=missing_in_draft; do not run a second Rendering.
"""
    if stage == "audit":
        return common + """

Perform all eight mandatory dimensions in this exact order: ruler_compliance, outline_canon, continuity,
character, judgment_execution, structure, style, wording. Semantically compare contract, plan, Skeleton,
Rendering, coverage, relevant state and active specs. Each issue needs a unique ID, legal severity/check_mode,
and must follow the exact generated `issues[]` nested contract below. Use `fallback_stage`, never the legacy
`fallback` alias. Do not change an issue's semantic finding merely to satisfy its structural contract.
Keep summary, dimension_results, metadata result/highest severity, and completion counts mathematically consistent.
Critical/major block release. Return a valid report even when content issues are found; do not revise the draft.
"""
    if stage == "reviser":
        return common + "\n\n" + render_revision_prompt_contract("reviser")
    if stage == "reaudit":
        return common + "\n\n" + render_revision_prompt_contract("reaudit")
    raise ValueError(f"Unsupported Codex executor stage: {stage}")


def _provider_failure(stage: str, message: str, *, retryable: bool = False) -> Exception:
    if stage in {"ruler", "judgment", "judgment_output_repair"}:
        return PlanningExecutorFailure("provider", message, retryable=retryable)
    if stage in {
        "generator_skeleton",
        "generator_rendering",
        "generator_skeleton_coverage_repair",
        "generator_rendering_coverage_repair",
    }:
        return GeneratorExecutorFailure("provider", message, retryable=retryable)
    if stage in {"reviser", "reaudit"}:
        return RevisionPipelineError("REVISION_EXECUTOR_FAILURE", stage, message, retryable=retryable)
    return AuditExecutorFailure("provider", message, retryable=retryable)


class CodexStageExecutor:
    """Real, provider-specific adapter for the provider-neutral stage protocols.

    The child Codex is always ephemeral and read-only. All durable files are transport
    evidence under the caller-provided test artifact directory, never model-authored
    project or production story files.
    """

    backend_name = "codex-cli-real"
    is_test_backend = False
    supports_judgment_repair = True
    supports_coverage_repair = True

    def __init__(
        self,
        *,
        workspace_root: Path,
        artifacts_root: Path,
        model: str | None = None,
        reasoning_effort: str | None = None,
        timeout_seconds: int = 900,
        executable: str | None = None,
    ):
        self.workspace_root = workspace_root.resolve()
        self.artifacts_root = artifacts_root.resolve()
        self._model_override = model
        self._reasoning_effort_override = reasoning_effort
        default_profile = CODEX_PROFILE_CONFIG["deep"]
        # Preserve the old public attributes for callers that inspect the
        # executor before its first call; run() replaces them with the stage's
        # effective values.
        self.model = model if model is not None else default_profile.model
        self.reasoning_effort = reasoning_effort if reasoning_effort is not None else default_profile.reasoning_effort
        self.timeout_seconds = timeout_seconds
        self.executable = _resolve_codex_executable(executable)
        self.records: list[CodexCallRecord] = []
        self.last_response_text = ""
        if not self.workspace_root.is_dir():
            raise FileNotFoundError(f"workspace root does not exist: {self.workspace_root}")
        self.artifacts_root.mkdir(parents=True, exist_ok=True)

    def profile_for_stage(self, stage_id: str) -> CodexStageProfile:
        """Return the effective profile, applying explicit legacy overrides."""

        profile = resolve_writing_stage_profile(stage_id)
        if profile.logical_profile == "none":
            return profile
        model = self._model_override if self._model_override is not None else profile.model
        effort = self._reasoning_effort_override if self._reasoning_effort_override is not None else profile.reasoning_effort
        return CodexStageProfile(profile.logical_profile, model, effort)

    @classmethod
    def status(cls, *, executable: str | None = None) -> dict[str, Any]:
        command = _resolve_codex_executable(executable)
        version = subprocess.run([command, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        login = subprocess.run([command, "login", "status"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        login_text = f"{login.stdout}\n{login.stderr}"
        return {
            "provider": "codex",
            "mode": "real",
            "available": version.returncode == 0,
            "authenticated": login.returncode == 0 and "logged in" in login_text.lower(),
            "adapter": "novel_rag.codex_executor.CodexStageExecutor",
            "executable": command,
            "version": version.stdout.strip() or version.stderr.strip(),
            "stages": {stage: True for stage in REAL_CODEX_STAGES},
        }

    def run(
        self,
        stage: str,
        system_spec: str,
        payload: Mapping[str, object],
        output_schema: Mapping[str, object],
    ) -> Mapping[str, object] | str:
        if stage not in REAL_CODEX_STAGES:
            raise _provider_failure(stage, f"unsupported stage: {stage}")
        profile = self.profile_for_stage(stage)
        if profile.logical_profile == "none" or not profile.model:
            raise _provider_failure(stage, "deterministic stage cannot invoke Codex")
        self.model = profile.model
        self.reasoning_effort = profile.reasoning_effort
        call_id = f"{len(self.records) + 1:02d}-{stage}-{uuid.uuid4().hex[:8]}"
        call_root = self.artifacts_root / call_id
        call_root.mkdir(parents=True, exist_ok=False)
        schema = _json_schema(output_schema)
        # The provider-neutral protocols intentionally describe only their root and
        # mandatory sections.  OpenAI strict structured outputs reject such open
        # objects unless every nested property is exhaustively duplicated in the
        # JSON Schema.  The pipeline validators are already the authoritative,
        # substantially richer contracts, so retain this schema as transport
        # evidence and enforce JSON shape in the prompt + validators instead of
        # silently narrowing the legal stage output at the provider boundary.
        schema_path = call_root / "protocol-output-contract.json"
        schema_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
        response_path = call_root / "last-message.json"
        events_path = call_root / "events.jsonl"
        stderr_path = call_root / "stderr.log"
        if stage in {
                "generator_skeleton",
                "generator_rendering",
                "generator_skeleton_coverage_repair",
                "generator_rendering_coverage_repair",
        }:
            contract_extension = render_coverage_prompt_contract(stage, payload)
        elif stage == "audit":
            contract_extension = render_audit_prompt_contract()
        else:
            contract_extension = ""
        prompt = "\n\n".join(value for value in (
            "You are the real semantic stage executor for an isolated fiction E2E test.",
            _stage_contract(stage, output_schema),
            contract_extension,
            "ACTIVE SYSTEM SPECIFICATIONS:\n" + system_spec,
            "STRUCTURED STAGE PAYLOAD:\n" + yaml.safe_dump(copy_json(payload), allow_unicode=True, sort_keys=False, width=140),
        ) if value)
        prompt_meta = {
            "stage": stage,
            "logical_profile": profile.logical_profile,
            "model": profile.model,
            "reasoning_effort": profile.reasoning_effort,
            "prompt_sha256": _sha256_text(prompt),
            "system_spec_sha256": _sha256_text(system_spec),
            "payload_sha256": _sha256_text(json.dumps(copy_json(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":"))),
            "schema_sha256": _sha256_text(json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(",", ":"))),
            "provider_schema_mode": "prompt_json_plus_pipeline_validation",
        }
        (call_root / "call-metadata.json").write_text(json.dumps(prompt_meta, ensure_ascii=False, indent=2), encoding="utf-8")
        command = [
            self.executable,
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox", "read-only",
            "--cd", str(self.workspace_root),
            "--model", profile.model,
            "--config", f'model_reasoning_effort="{profile.reasoning_effort}"',
            "--color", "never",
            "--json",
            "--output-last-message", str(response_path),
            "-",
        ]
        started = datetime.now(timezone.utc)
        before = time.monotonic()
        try:
            completed = subprocess.run(
                command,
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_seconds,
                env={**os.environ, "NO_COLOR": "1"},
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"Codex stage timed out after {self.timeout_seconds}s: {stage}") from exc
        duration = time.monotonic() - before
        events_path.write_text(completed.stdout, encoding="utf-8")
        stderr_path.write_text(completed.stderr, encoding="utf-8")
        response = response_path.read_text(encoding="utf-8") if response_path.is_file() else ""
        self.last_response_text = response
        finished = datetime.now(timezone.utc)
        record = CodexCallRecord(
            call_id=call_id,
            stage=stage,
            started_at=started.isoformat(),
            finished_at=finished.isoformat(),
            duration_seconds=duration,
            exit_code=completed.returncode,
            response_sha256=_sha256_text(response) if response else None,
            artifact_root=str(call_root),
            logical_profile=profile.logical_profile,
            model=profile.model,
            reasoning_effort=profile.reasoning_effort,
        )
        self.records.append(record)
        if completed.returncode != 0:
            message = completed.stderr.strip().splitlines()[-1] if completed.stderr.strip() else "Codex CLI exited without a response"
            raise _provider_failure(stage, f"Codex CLI failed ({completed.returncode}): {message}", retryable=True)
        if not response.strip():
            raise _provider_failure(stage, "Codex CLI returned an empty final response", retryable=True)
        parsed = _extract_json_object(response)
        if parsed is None:
            return response
        if not isinstance(parsed, dict):
            raise _provider_failure(stage, "Codex final response was not a JSON object")
        normalized = _normalize_stage_output(parsed, str(output_schema.get("root") or ""))
        return normalized if normalized is not None else parsed




    def manifest(self) -> dict[str, Any]:
        return {
            "executor": {
                "provider": "codex",
                "mode": "real",
                "backend": self.backend_name,
                "model": self.model,
                "reasoning_effort": self.reasoning_effort,
                "stage_profiles": {
                    stage: self.profile_for_stage(stage).as_dict()
                    for stage in WRITING_STAGE_PROFILES
                },
                "judgment_contract_version": JUDGMENT_CONTRACT_VERSION,
                "generator_coverage_contract_version": COVERAGE_CONTRACT_VERSION,
                "workspace_sandbox": "read-only",
                "ephemeral": True,
                "stages": list(REAL_CODEX_STAGES),
                "calls": [record.as_dict() for record in self.records],
            }
        }


def _extract_json_object(value: str) -> Any:
    """Parse the first top-level JSON object in a provider response.

    Providers sometimes prefix the required JSON with a short prose line (for
    example "All sections validated as standalone JSON.") or append stray
    trailing characters (for example one extra closing brace).  The stage
    parsers require a pure object, so locate the first plausible JSON object
    and tolerate trailing junk.  A non-JSON response is returned as None and
    handled by callers.
    """

    text = value.strip()
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError, ValueError):
        pass
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        start = text.find("{", pos)
        if start < 0:
            return None
        try:
            obj, _end = decoder.raw_decode(text[start:])
            return obj
        except (json.JSONDecodeError, TypeError, ValueError):
            pos = start + 1


def _normalize_stage_output(parsed: Mapping[str, Any], root: str) -> Mapping[str, Any] | None:
    """Fold contract sections the model misplaced at top level back into the root.

    Every stage contract demands exactly one top-level key (``root``) with all
    sections inside it.  Weaker providers occasionally emit the same sections
    as sibling top-level keys instead (for example ``outline_binding`` beside
    ``execution_contract``).  This mechanical repair reconstructs the mandated
    single-root shape; the pipeline validators still enforce the full contract
    on the merged object, so no validation is relaxed.  Returns None when the
    output already conforms or cannot be safely repaired.
    """

    if not root or root not in parsed:
        return None
    if set(parsed) == {root}:
        return None
    root_value = parsed[root]
    if not isinstance(root_value, dict):
        return None
    merged = dict(root_value)
    for key, value in parsed.items():
        if key == root or key in merged:
            continue
        merged[key] = value
    return {root: merged}
