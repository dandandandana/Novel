from __future__ import annotations

import json
from pathlib import Path

from novel_rag.codex_executor import CodexStageExecutor, _json_schema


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
