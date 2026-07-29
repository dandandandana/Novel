from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

import yaml

from .contracts import KNOWLEDGE_SCHEMA_VERSION, KnowledgeScope, KnowledgeState, sha256_bytes, sha256_value, snapshot_token
from .errors import KnowledgeError
from .events import build_lifecycle_event
from .planner import resolve_import_plan, validate_proposal
from .quarantine import create_upload as quarantine_upload
from .quarantine import import_root, utc_now
from .scope import resolve_scope
from .transaction import build_exact_approval, publish, rollback_published, verify_publish


ProposalExecutor = Callable[[str, Mapping[str, Any]], Mapping[str, Any]]


class KnowledgeService:
    """Authoritative Knowledge lifecycle; transports only call these intents."""

    def __init__(self, library_root: Path, index_root: Path, *, capabilities: Iterable[str] = ()) -> None:
        self.library_root = library_root.resolve()
        self.index_root = index_root.resolve()
        self.caller_capabilities = frozenset(capabilities)

    def create_upload(
        self,
        *,
        command_id: str,
        scope_kind: str,
        story_id: str | None,
        timeline_id: str | None,
        filename: str,
        media_type: str,
        content: bytes,
    ) -> dict[str, Any]:
        scope = resolve_scope(
            self.library_root,
            kind=scope_kind,
            story_id=story_id,
            timeline_id=timeline_id,
            capabilities=self.caller_capabilities,
        )
        request = {
            "scope": scope.as_dict(), "filename": filename, "media_type": media_type,
            "content_sha256": sha256_bytes(content),
        }
        import_id = "ki-" + sha256_value({"command_id": command_id})[:24]
        root = import_root(self.library_root, scope, import_id)
        prior = self._existing_command(root, command_id, request)
        if prior is not None:
            return prior
        _, receipt = quarantine_upload(
            self.library_root, scope, filename=filename, media_type=media_type,
            content=content, import_id=import_id,
        )
        snapshot = {
            "schema_version": KNOWLEDGE_SCHEMA_VERSION,
            "import_id": import_id,
            "scope": scope.as_dict(),
            "state": KnowledgeState.STAGED.value,
            "upload": receipt,
            "source_upload_sha256": receipt["upload_sha256"],
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }
        self._save_snapshot(root, snapshot)
        result = self.get_import_snapshot(import_id, scope=scope)
        self._save_command(root, command_id, request, result)
        return result

    def analyze_import(
        self,
        import_id: str,
        *,
        command_id: str,
        executor: ProposalExecutor,
        scope: KnowledgeScope,
    ) -> dict[str, Any]:
        root, snapshot = self._load(import_id, scope)
        request = {"import_id": import_id, "operation": "analyze_import", "source": snapshot["source_upload_sha256"]}
        prior = self._existing_command(root, command_id, request)
        if prior is not None:
            return prior
        self._require_state(snapshot, {KnowledgeState.STAGED})
        snapshot["state"] = KnowledgeState.ANALYZING.value
        self._save_snapshot(root, snapshot)
        receipt = snapshot["upload"]
        upload = next((root / "uploads").glob(f"{receipt['upload_id']}-*"), None)
        if upload is None:
            raise KnowledgeError("KNOWLEDGE_UPLOAD_MISSING", "隔离区上传文件不存在")
        proposal = dict(executor(upload.read_text(encoding="utf-8"), receipt))
        proposal.setdefault("schema_version", KNOWLEDGE_SCHEMA_VERSION)
        proposal["import_id"] = import_id
        proposal["source_upload_sha256"] = snapshot["source_upload_sha256"]
        result = self._set_proposal(root, snapshot, proposal, source="ai")
        self._save_command(root, command_id, request, result)
        return result

    def update_proposal(
        self,
        import_id: str,
        proposal: Mapping[str, Any],
        *,
        command_id: str,
        scope: KnowledgeScope,
    ) -> dict[str, Any]:
        root, snapshot = self._load(import_id, scope)
        request = {"operation": "update_proposal", "proposal": proposal}
        prior = self._existing_command(root, command_id, request)
        if prior is not None:
            return prior
        self._require_state(snapshot, {
            KnowledgeState.STAGED, KnowledgeState.PROPOSAL_READY, KnowledgeState.VALIDATION_FAILED,
            KnowledgeState.READY_FOR_CONFIRMATION, KnowledgeState.AWAITING_APPROVAL,
        })
        value = dict(proposal)
        value["schema_version"] = KNOWLEDGE_SCHEMA_VERSION
        value["import_id"] = import_id
        value["source_upload_sha256"] = snapshot["source_upload_sha256"]
        result = self._set_proposal(root, snapshot, value, source="user")
        self._save_command(root, command_id, request, result)
        return result

    def validate_proposal(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: KnowledgeScope,
    ) -> dict[str, Any]:
        root, snapshot = self._load(import_id, scope)
        request = {"operation": "validate_proposal", "proposal_sha256": snapshot.get("proposal_sha256")}
        prior = self._existing_command(root, command_id, request)
        if prior is not None:
            return prior
        self._require_state(snapshot, {KnowledgeState.PROPOSAL_READY, KnowledgeState.VALIDATION_FAILED})
        proposal = self._read(root / "proposal.yaml")
        snapshot["state"] = KnowledgeState.VALIDATING.value
        self._save_snapshot(root, snapshot)
        report = validate_proposal(proposal, scope=scope, source_upload_sha256=str(snapshot["source_upload_sha256"]))
        self._write(root / "validation.yaml", report)
        snapshot["validation_sha256"] = report["validation_sha256"]
        if report["status"] != "passed":
            snapshot["state"] = KnowledgeState.VALIDATION_FAILED.value
            self._save_snapshot(root, snapshot)
            result = self.get_import_snapshot(import_id, scope=scope)
            self._save_command(root, command_id, request, result)
            return result
        plan = resolve_import_plan(self.library_root, proposal, scope=scope, validation_report=report)
        self._write(root / "resolved-plan.yaml", plan)
        preview = self._build_preview(plan)
        self._write(root / "preview.yaml", preview)
        snapshot.update({
            "plan_sha256": plan["import_plan_sha256"],
            "preview_sha256": preview["preview_sha256"],
            "state": KnowledgeState.READY_FOR_CONFIRMATION.value,
        })
        self._save_snapshot(root, snapshot)
        result = self.get_import_snapshot(import_id, scope=scope)
        self._save_command(root, command_id, request, result)
        return result

    def approve_knowledge_publish(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: KnowledgeScope,
        expected_snapshot_token: str,
        approved_plan_sha256: str,
        documents: Sequence[Mapping[str, str]],
    ) -> dict[str, Any]:
        root, snapshot = self._load(import_id, scope)
        request = {
            "operation": "approve_knowledge_publish", "expected_snapshot_token": expected_snapshot_token,
            "approved_plan_sha256": approved_plan_sha256, "documents": list(documents),
        }
        prior = self._existing_command(root, command_id, request)
        if prior is not None:
            return prior
        plan = self._read(root / "resolved-plan.yaml")
        current_state = KnowledgeState(snapshot["state"])
        if current_state == KnowledgeState.READY_FOR_CONFIRMATION:
            if expected_snapshot_token != snapshot_token(snapshot):
                raise KnowledgeError("KNOWLEDGE_SNAPSHOT_STALE", "Import snapshot 已变化，请重新检查 Preview")
            if plan.get("structural_conflicts"):
                raise KnowledgeError("KNOWLEDGE_STRUCTURAL_CONFLICT", "存在阻塞性结构冲突")
            approval = build_exact_approval(
                plan, approved_plan_sha256=approved_plan_sha256, documents=documents,
            )
            self._write(root / "approval.yaml", approval)
            self._save_pending_command(root, command_id, request)
            snapshot.update({"approval_sha256": approval["approval_sha256"], "state": KnowledgeState.AWAITING_APPROVAL.value})
            self._save_snapshot(root, snapshot)
        elif current_state in {
            KnowledgeState.AWAITING_APPROVAL, KnowledgeState.PUBLISHING,
            KnowledgeState.VERIFYING, KnowledgeState.VERIFIED,
        }:
            approval = self._read(root / "approval.yaml")
            build_exact_approval(plan, approved_plan_sha256=approved_plan_sha256, documents=documents)
            if current_state == KnowledgeState.VERIFIED:
                result = self.get_import_snapshot(import_id, scope=scope)
                self._save_command(root, command_id, request, result)
                return result
        else:
            self._require_state(snapshot, {KnowledgeState.READY_FOR_CONFIRMATION})

        transaction_root = root / "transaction"
        snapshot["state"] = KnowledgeState.PUBLISHING.value
        self._save_snapshot(root, snapshot)
        try:
            journal = publish(
                self.library_root, self.index_root, plan, approval,
                transaction_root=transaction_root,
            )
            snapshot.update({"transaction_id": journal["transaction_id"], "state": KnowledgeState.VERIFYING.value})
            self._save_snapshot(root, snapshot)
            verification = verify_publish(self.library_root, self.index_root, plan)
            self._write(root / "verification.yaml", verification)
            snapshot["verification_sha256"] = verification["verification_sha256"]
            if verification["status"] != "passed":
                rollback_published(transaction_root)
                snapshot["state"] = KnowledgeState.VERIFICATION_FAILED.value
                snapshot["production_effect"] = "rollback_verified"
            else:
                snapshot["state"] = KnowledgeState.VERIFIED.value
                snapshot["production_effect"] = "commit_verified"
        except Exception as exc:
            journal_path = transaction_root / "transaction-journal.yaml"
            if journal_path.is_file():
                journal = self._read(journal_path)
                if journal.get("status") == "COMMITTED":
                    rollback_published(transaction_root)
            snapshot["state"] = KnowledgeState.PUBLISH_FAILED.value
            snapshot["production_effect"] = self._production_effect(transaction_root)
            error = exc if isinstance(exc, KnowledgeError) else KnowledgeError("KNOWLEDGE_VERIFICATION_FAILED", str(exc))
            snapshot["last_error"] = error.as_dict()
            self._save_snapshot(root, snapshot)
            raise error from exc if error is not exc else None
        self._save_snapshot(root, snapshot)
        result = self.get_import_snapshot(import_id, scope=scope)
        self._save_command(root, command_id, request, result)
        return result

    def confirm_reference_import(
        self,
        import_id: str,
        *,
        command_id: str,
        scope: KnowledgeScope,
        expected_snapshot_token: str,
        approved_plan_sha256: str,
        documents: Sequence[Mapping[str, str]],
    ) -> dict[str, Any]:
        plan = self._read(import_root(self.library_root, scope, import_id) / "resolved-plan.yaml")
        if any(row.get("document_type") != "reference" for row in plan.get("documents", [])):
            raise KnowledgeError("KNOWLEDGE_CONFIRMATION_INVALID", "轻量 Reference 确认不能发布 Canon")
        return self.approve_knowledge_publish(
            import_id,
            command_id=command_id,
            scope=scope,
            expected_snapshot_token=expected_snapshot_token,
            approved_plan_sha256=approved_plan_sha256,
            documents=documents,
        )

    def cancel_import(self, import_id: str, *, command_id: str, scope: KnowledgeScope) -> dict[str, Any]:
        root, snapshot = self._load(import_id, scope)
        request = {"operation": "cancel_import", "state": snapshot["state"]}
        prior = self._existing_command(root, command_id, request)
        if prior is not None:
            return prior
        self._require_state(snapshot, {
            KnowledgeState.STAGED, KnowledgeState.PROPOSAL_READY, KnowledgeState.VALIDATION_FAILED,
            KnowledgeState.READY_FOR_CONFIRMATION,
        })
        snapshot["state"] = KnowledgeState.CANCELLED.value
        snapshot["production_effect"] = "verified_unchanged"
        self._save_snapshot(root, snapshot)
        result = self.get_import_snapshot(import_id, scope=scope)
        self._save_command(root, command_id, request, result)
        return result

    def get_import_snapshot(self, import_id: str, *, scope: KnowledgeScope) -> dict[str, Any]:
        _, snapshot = self._load(import_id, scope)
        result = dict(snapshot)
        result["snapshot_token"] = snapshot_token(snapshot)
        result["capabilities"] = self._capabilities(KnowledgeState(snapshot["state"]))
        result["cleanup_eligible"] = snapshot["state"] in {
            KnowledgeState.CANCELLED.value,
            KnowledgeState.VERIFIED.value,
        }
        return result

    def get_artifact(self, import_id: str, name: str, *, scope: KnowledgeScope) -> dict[str, Any]:
        if name not in {"proposal", "validation", "resolved-plan", "preview", "approval", "verification", "transaction/transaction-journal"}:
            raise KnowledgeError("KNOWLEDGE_ARTIFACT_INVALID", "未知或不可公开的 Knowledge artifact")
        root, _ = self._load(import_id, scope)
        return self._read(root / f"{name}.yaml")

    def _set_proposal(self, root: Path, snapshot: dict[str, Any], proposal: Mapping[str, Any], *, source: str) -> dict[str, Any]:
        value = dict(proposal)
        proposal_sha = sha256_value(value)
        self._write(root / "proposal.yaml", value)
        for name in ("validation.yaml", "resolved-plan.yaml", "preview.yaml", "approval.yaml", "verification.yaml"):
            (root / name).unlink(missing_ok=True)
        snapshot.update({
            "proposal_sha256": proposal_sha,
            "proposal_source": source,
            "state": KnowledgeState.PROPOSAL_READY.value,
            "validation_sha256": None,
            "plan_sha256": None,
            "preview_sha256": None,
            "approval_sha256": None,
            "verification_sha256": None,
            "transaction_id": None,
            "production_effect": "verified_unchanged",
        })
        self._save_snapshot(root, snapshot)
        return self.get_import_snapshot(str(snapshot["import_id"]), scope=KnowledgeScope(**snapshot["scope"]))

    def _build_preview(self, plan: Mapping[str, Any]) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        for action in plan.get("documents", []):
            old = ""
            destination = _path_from_library(self.library_root, str(action["resolved_destination"]))
            if destination.is_file():
                old = destination.read_text(encoding="utf-8")
            new = yaml.safe_dump(action["normalized_document"], allow_unicode=True, sort_keys=False)
            diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(), fromfile="current", tofile="proposed", lineterm=""))
            rows.append({key: action.get(key) for key in (
                "proposal_document_id", "normalized_document_sha256", "title", "document_type",
                "resolved_destination", "resolved_document_key", "current_version", "proposed_version",
                "resolved_supersedes", "duplicate_status", "semantic_conflict_advisories",
                "retrieval_queries",
            )} | {"validation_status": "passed", "structural_conflicts": [], "diff": diff, "index_effect": "target_scope_only"})
        preview = {
            "schema_version": KNOWLEDGE_SCHEMA_VERSION,
            "import_id": plan.get("import_id"),
            "target_scope": plan.get("target_scope"),
            "source_upload_sha256": plan.get("source_upload_sha256"),
            "import_plan_sha256": plan.get("import_plan_sha256"),
            "documents": rows,
            "structural_conflicts": plan.get("structural_conflicts", []),
            "approval_required": True,
        }
        preview["preview_sha256"] = sha256_value(preview)
        return preview

    @staticmethod
    def _capabilities(state: KnowledgeState) -> list[str]:
        values = {
            KnowledgeState.STAGED: ["analyze_import", "update_proposal", "cancel_import"],
            KnowledgeState.PROPOSAL_READY: ["update_proposal", "validate_proposal", "cancel_import"],
            KnowledgeState.VALIDATION_FAILED: ["update_proposal", "validate_proposal", "cancel_import"],
            KnowledgeState.READY_FOR_CONFIRMATION: ["update_proposal", "confirm_reference_import", "approve_knowledge_publish", "cancel_import"],
        }
        return values.get(state, [])

    @staticmethod
    def _require_state(snapshot: Mapping[str, Any], allowed: set[KnowledgeState]) -> None:
        state = KnowledgeState(str(snapshot.get("state")))
        if state not in allowed:
            raise KnowledgeError("KNOWLEDGE_COMMAND_NOT_ALLOWED", f"{state.value} 状态不允许该命令")

    def _load(self, import_id: str, scope: KnowledgeScope) -> tuple[Path, dict[str, Any]]:
        root = import_root(self.library_root, scope, import_id)
        snapshot = self._read(root / "snapshot.yaml")
        if snapshot.get("scope") != scope.as_dict():
            raise KnowledgeError("KNOWLEDGE_SCOPE_INVALID", "Import 不属于请求的 scope")
        return root, snapshot

    def _save_snapshot(self, root: Path, snapshot: dict[str, Any]) -> None:
        previous_state = None
        snapshot_path = root / "snapshot.yaml"
        if snapshot_path.is_file():
            previous_state = self._read(snapshot_path).get("state")
        snapshot["updated_at"] = utc_now()
        self._write(snapshot_path, snapshot)
        if previous_state != snapshot.get("state"):
            event = build_lifecycle_event(snapshot, str(previous_state) if previous_state else None)
            self._write(root / "events" / f"{event['event_id']}.yaml", event)

    @staticmethod
    def _write(path: Path, value: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(yaml.safe_dump(dict(value), allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
        temporary.replace(path)

    @staticmethod
    def _read(path: Path) -> dict[str, Any]:
        if not path.is_file():
            raise KnowledgeError("KNOWLEDGE_ARTIFACT_MISSING", f"缺少 Knowledge artifact: {path.name}")
        value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(value, dict):
            raise KnowledgeError("KNOWLEDGE_ARTIFACT_INVALID", f"Knowledge artifact 必须是映射: {path.name}")
        return value

    def _existing_command(self, root: Path, command_id: str, request: Mapping[str, Any]) -> dict[str, Any] | None:
        if not command_id or any(part in command_id for part in ("/", "\\", "..")):
            raise KnowledgeError("KNOWLEDGE_COMMAND_INVALID", "command_id 包含非法路径片段")
        path = root / "command-receipts" / f"{command_id}.yaml"
        if not path.is_file():
            return None
        receipt = self._read(path)
        request_sha = sha256_value(request)
        if receipt.get("request_sha256") != request_sha:
            raise KnowledgeError("COMMAND_ID_REUSE_CONFLICT", "相同 command_id 被用于不同请求")
        result = receipt.get("result")
        return dict(result) if isinstance(result, Mapping) else None

    def _save_command(self, root: Path, command_id: str, request: Mapping[str, Any], result: Mapping[str, Any]) -> None:
        self._write(root / "command-receipts" / f"{command_id}.yaml", {
            "command_id": command_id,
            "request_sha256": sha256_value(request),
            "result": dict(result),
            "completed_at": utc_now(),
        })

    def _save_pending_command(self, root: Path, command_id: str, request: Mapping[str, Any]) -> None:
        self._write(root / "command-receipts" / f"{command_id}.yaml", {
            "command_id": command_id,
            "request_sha256": sha256_value(request),
            "status": "accepted",
            "accepted_at": utc_now(),
        })

    @staticmethod
    def _production_effect(transaction_root: Path) -> str:
        path = transaction_root / "transaction-journal.yaml"
        if not path.is_file():
            return "verified_unchanged"
        value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return "rollback_verified" if value.get("status") == "ROLLED_BACK" else "unknown"


def _path_from_library(library_root: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise KnowledgeError("KNOWLEDGE_TARGET_INVALID", "Preview target 不是安全相对路径")
    return library_root / path
