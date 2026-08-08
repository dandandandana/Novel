from __future__ import annotations

from types import SimpleNamespace

from novel_rag.gui_middleware.presentation import runtime_progress
from novel_rag.gui_middleware.queries import GuiQueryService


def test_phase5_runtime_progress_is_presented_without_exporting_state_semantics():
    cases = {
        "AUDIT_RUNNING": ("audit", True, False),
        "STOP_BEFORE_REVISION": ("revision", False, False),
        "REVISING": ("revision", True, False),
        "REAUDIT_RUNNING": ("audit", True, False),
        "AWAITING_USER_APPROVAL": ("approval", False, False),
        "USER_APPROVED": ("state_delta", True, False),
        "WRITEBACK_COMMITTING": ("writeback", True, False),
        "WRITEBACK_COMMITTED": ("verification", False, False),
        "FAILED": ("technical_failure", False, True),
    }
    for runtime_state, expected in cases.items():
        presented = runtime_progress(runtime_state)
        assert (presented["phase"], presented["busy"], presented["failed"]) == expected
        assert presented["known"] is True
        assert runtime_state not in presented.values()

    unknown = runtime_progress("FUTURE_RUNTIME_STATE")
    assert unknown == {
        "phase": "unknown",
        "label": "状态需要新版客户端支持",
        "description": "已安全禁用未知状态下的操作。",
        "busy": False,
        "failed": True,
        "known": False,
    }


def test_review_view_uses_reaudit_for_the_active_reviser_draft():
    task = {
        "task_id": "task-a",
        "active_draft": {"producer": "reviser", "artifact_id": "draft-b"},
        "artifacts": [
            {"artifact_type": "audit_report", "artifact_id": "audit-a"},
            {"artifact_type": "reaudit_report", "artifact_id": "reaudit-b"},
        ],
    }
    report_record = {
        "artifact_type": "reaudit_report",
        "artifact_id": "reaudit-b",
        "sha256": "b" * 64,
        "status": "validated",
    }
    report = {
        "metadata": {"result": "fail"},
        "original_issue_resolutions": [
            {"issue_id": "issue-1", "resolution": "unresolved", "evidence": "结尾仍缺少因果落点。"},
            {"issue_id": "issue-2", "resolution": "resolved", "evidence": "已解决。"},
        ],
        "new_issues": [{"issue_id": "new-1", "title": "新增问题", "severity": "major"}],
        "release_decision": {"release_allowed": False},
    }
    service = object.__new__(GuiQueryService)
    service.scope = SimpleNamespace(task=lambda *_args: task)
    requested: list[str] = []

    def artifact_value(*args):
        requested.append(args[-1])
        return report_record, report

    service._artifact_value = artifact_value
    view = service.get_review_view("story-a", "main", "task-a")

    assert requested == ["reaudit_report"]
    assert view["audit"]["kind"] == "re_audit"
    assert view["audit"]["release_allowed"] is False
    assert view["audit"]["issue_count"] == 2
    assert view["audit"]["issues"][0]["issue_id"] == "issue-1"
    assert view["content_ref"] == "artifact:task-a:reaudit-b"


def test_full_audit_release_gate_remains_visible_to_the_gui_projection():
    task = {
        "task_id": "task-a",
        "active_draft": {"producer": "author", "artifact_id": "draft-c"},
        "artifacts": [{"artifact_type": "audit_report", "artifact_id": "audit-c"}],
    }
    service = object.__new__(GuiQueryService)
    service.scope = SimpleNamespace(task=lambda *_args: task)
    service._artifact_value = lambda *_args: (
        {"artifact_type": "audit_report", "artifact_id": "audit-c", "sha256": "c" * 64, "status": "validated"},
        {
            "metadata": {"result": "fail"},
            "issues": [{"issue_id": "continuity-1", "severity": "major"}],
            "completion": {"release_allowed": False},
        },
    )

    view = service.get_review_view("story-a", "main", "task-a")
    assert view["audit"]["kind"] == "full_audit"
    assert view["audit"]["release_allowed"] is False
    assert view["audit"]["result"] == "fail"
    assert view["audit"]["issue_count"] == 1
