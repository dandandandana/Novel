from __future__ import annotations

import sys

import yaml

from novel_rag import cli


class StubRuntimeService:
    def __init__(self):
        self.calls = []

    def start(self, request, **kwargs):
        self.calls.append(("start", request, kwargs))
        return {"runtime_result": {"status": "STOP_BEFORE_REVISION"}}

    def resume(self, task_id, **kwargs):
        self.calls.append(("resume", task_id, kwargs))
        return {"runtime_result": {"already_at_terminal_boundary": True, "model_calls": 0}}

    def retry(self, task_id, **kwargs):
        self.calls.append(("retry", task_id, kwargs))
        return {"runtime_result": {"status": "STOP_BEFORE_REVISION"}}

    def inspect(self, task_id, **kwargs):
        self.calls.append(("inspect", task_id, kwargs))
        return {"runtime_inspection": {"task_id": task_id}}

    def list(self, **kwargs):
        self.calls.append(("list", kwargs))
        return {"runtime_tasks": []}

    def cancel(self, task_id, **kwargs):
        self.calls.append(("cancel", task_id, kwargs))
        return {"runtime_task": {"task_id": task_id, "status": "CANCELLED"}}

    def cleanup(self, **kwargs):
        self.calls.append(("cleanup", kwargs))
        return {"runtime_cleanup": {"dry_run": kwargs["dry_run"]}}


def test_runtime_start_cli_delegates_to_service(monkeypatch, capsys):
    service = StubRuntimeService()
    monkeypatch.setattr(cli, "_runtime_service", lambda args: service)
    monkeypatch.setattr(sys, "argv", [
        "novel-rag", "runtime", "start", "--story-id", "story-one", "--timeline-id", "main",
        "--volume", "1", "--chapter", "2", "--task-id", "task-cli-1",
    ])

    assert cli.main() == 0

    assert service.calls[0][0] == "start"
    assert service.calls[0][1]["request_id"] == "task-cli-1"
    assert yaml.safe_load(capsys.readouterr().out)["runtime_result"]["status"] == "STOP_BEFORE_REVISION"


def test_runtime_cleanup_defaults_to_dry_run(monkeypatch, capsys):
    service = StubRuntimeService()
    monkeypatch.setattr(cli, "_runtime_service", lambda args: service)
    monkeypatch.setattr(sys, "argv", ["novel-rag", "runtime", "cleanup", "--story", "story-one"])

    assert cli.main() == 0

    assert service.calls == [("cleanup", {"story_id": "story-one", "older_than_seconds": None, "dry_run": True})]
    assert yaml.safe_load(capsys.readouterr().out)["runtime_cleanup"]["dry_run"] is True


def test_runtime_parser_exposes_all_service_commands():
    parser = cli.build_parser()
    help_text = parser.format_help()
    assert "runtime" in help_text
    runtime_action = next(action for action in parser._actions if action.dest == "command")
    runtime_parser = runtime_action.choices["runtime"]
    runtime_subcommands = next(action for action in runtime_parser._actions if action.dest == "runtime_command")
    assert set(runtime_subcommands.choices) == {
        "start", "resume", "retry", "inspect", "list", "cancel", "cleanup", "authorize-revision",
            "submit-author-edit", "approve", "writeback-dry-run", "writeback",
    }


def test_runtime_executor_flags_are_optional_overrides():
    parser = cli.build_parser()
    args = parser.parse_args([
        "runtime", "start", "--story-id", "story-one", "--timeline-id", "main",
        "--volume", "1", "--chapter", "2",
    ])
    assert args.model is None
    assert args.reasoning_effort is None
