from __future__ import annotations

import json
from pathlib import Path

from novel_rag.codex_executor import (
    CODEX_PROFILE_CONFIG,
    REAL_CODEX_STAGES,
    WRITING_STAGE_PROFILES,
    CodexStageExecutor,
    _json_schema,
    resolve_writing_stage_profile,
)


def test_writing_stage_profiles_are_central_and_stage_specific():
    assert WRITING_STAGE_PROFILES["ruler"] == "deep"
    assert WRITING_STAGE_PROFILES["generator_skeleton"] == "balanced"
    assert WRITING_STAGE_PROFILES["generator_rendering"] == "deep"
    assert WRITING_STAGE_PROFILES["reviser"] == "deep"
    assert WRITING_STAGE_PROFILES["cosmetic_reviser"] == "fast"
    assert WRITING_STAGE_PROFILES["character_reviser"] == "deep"
    assert WRITING_STAGE_PROFILES["state_delta_extraction"] == "deep"
    assert WRITING_STAGE_PROFILES["revision_plan"] == "none"
    assert set(REAL_CODEX_STAGES) <= set(WRITING_STAGE_PROFILES)
    assert resolve_writing_stage_profile("generator_skeleton").reasoning_effort == "medium"
    assert resolve_writing_stage_profile("revision_plan") == CODEX_PROFILE_CONFIG["none"]


def test_planning_schema_is_normalized_to_single_root():
    schema = _json_schema({"root": "execution_contract", "required_sections": ["identity", "task"]})
    assert schema["required"] == ["execution_contract"]
    assert schema["properties"]["execution_contract"]["required"] == ["identity", "task"]


def test_real_adapter_invokes_ephemeral_read_only_codex_without_fake(monkeypatch, tmp_path):
    calls = []

    class Completed:
        returncode = 0
        stdout = '{"type":"message"}\n'
        stderr = ""

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        output = Path(command[command.index("--output-last-message") + 1])
        output.write_text(json.dumps({"execution_contract": {"identity": {}, "task": {}}}), encoding="utf-8")
        return Completed()

    monkeypatch.setattr("novel_rag.codex_executor.subprocess.run", fake_run)
    executable = tmp_path / "codex.cmd"
    executable.write_text("fixture", encoding="utf-8")
    executor = CodexStageExecutor(workspace_root=tmp_path, artifacts_root=tmp_path / "calls", executable=str(executable))
    result = executor.run(
        "ruler",
        "fixture spec",
        {"ruler_input": {"task_scope": {}, "outline_contract": {}}},
        {"root": "execution_contract", "required_sections": ["identity", "task"]},
    )
    command, kwargs = calls[0]
    assert result["execution_contract"]["identity"] == {}
    assert "--ephemeral" in command
    assert command[command.index("--sandbox") + 1] == "read-only"
    assert "--output-schema" not in command
    assert (tmp_path / "calls" / executor.records[0].call_id / "protocol-output-contract.json").is_file()
    assert kwargs["input"]
    assert executor.is_test_backend is False
    assert executor.manifest()["executor"]["calls"][0]["stage"] == "ruler"


def test_explicit_model_and_effort_still_override_semantic_stage_profile(tmp_path):
    executable = tmp_path / "codex.cmd"
    executable.write_text("fixture", encoding="utf-8")
    executor = CodexStageExecutor(
        workspace_root=tmp_path,
        artifacts_root=tmp_path / "calls",
        model="legacy-model",
        reasoning_effort="xhigh",
        executable=str(executable),
    )
    assert executor.profile_for_stage("generator_skeleton").model == "legacy-model"
    assert executor.profile_for_stage("generator_skeleton").reasoning_effort == "xhigh"
    assert executor.profile_for_stage("revision_plan") == CODEX_PROFILE_CONFIG["none"]


def test_real_adapter_uses_stage_profile_for_cli_invocation(monkeypatch, tmp_path):
    calls = []

    class Completed:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(command, **kwargs):
        calls.append(command)
        output = Path(command[command.index("--output-last-message") + 1])
        output.write_text("{}", encoding="utf-8")
        return Completed()

    monkeypatch.setattr("novel_rag.codex_executor.subprocess.run", fake_run)
    executable = tmp_path / "codex.cmd"
    executable.write_text("fixture", encoding="utf-8")
    executor = CodexStageExecutor(workspace_root=tmp_path, artifacts_root=tmp_path / "calls", executable=str(executable))
    executor.run("generator_skeleton", "spec", {}, {"root": "skeleton_output"})
    command = calls[0]
    assert command[command.index("--model") + 1] == "gpt-5.6-sol"
    assert command[command.index("--config") + 1] == 'model_reasoning_effort="medium"'
    assert executor.records[0].logical_profile == "balanced"


def test_extract_json_object_strips_leading_prose_prefix():
    from novel_rag.codex_executor import _extract_json_object

    raw = (
        "All sections validated as standalone JSON. Assembling the final "
        'single-object contract.\n\n{"execution_contract": {"identity": {}, "task": {}}}'
    )
    parsed = _extract_json_object(raw)
    assert parsed == {"execution_contract": {"identity": {}, "task": {}}}
    assert _extract_json_object('{"a": 1}') == {"a": 1}
    assert _extract_json_object("no json here") is None


def test_extract_json_object_tolerates_trailing_garbage_and_extra_braces():
    from novel_rag.codex_executor import _extract_json_object

    # Model appended one stray closing brace after the real JSON object.
    raw = '{"execution_contract": {"identity": {}}} }'
    assert _extract_json_object(raw) == {"execution_contract": {"identity": {}}}

    # Prose prefix plus valid JSON plus trailing garbage.
    raw2 = "Validated.\n\n{\"execution_contract\": {\"task\": {}}}\n--- done ---"
    assert _extract_json_object(raw2) == {"execution_contract": {"task": {}}}


def test_normalize_stage_output_folds_misplaced_sections_into_root():
    from novel_rag.codex_executor import _normalize_stage_output

    # Model placed contract sections beside the root instead of inside it.
    parsed = {
        "execution_contract": {"identity": {}, "task": {}},
        "outline_binding": {"coverage": []},
        "downstream_requirements": {"judgment_must_preserve": []},
    }
    normalized = _normalize_stage_output(parsed, "execution_contract")
    assert normalized is not None
    assert set(normalized) == {"execution_contract"}
    assert normalized["execution_contract"]["outline_binding"] == {"coverage": []}
    assert normalized["execution_contract"]["downstream_requirements"] == {"judgment_must_preserve": []}

    # Already single-root: no repair.
    assert _normalize_stage_output({"execution_contract": {"a": 1}}, "execution_contract") is None
    # Root absent: cannot repair.
    assert _normalize_stage_output({"outline_binding": {}}, "execution_contract") is None
    # Duplicate sections already present inside root are not overwritten.
    assert _normalize_stage_output(
        {"execution_contract": {"outline_binding": {"coverage": [1]}}, "outline_binding": {"coverage": [2]}},
        "execution_contract",
    ) == {"execution_contract": {"outline_binding": {"coverage": [1]}}}
