from __future__ import annotations

import argparse
import json
import mimetypes
import re
import secrets
from email import policy
from email.parser import BytesParser
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import parse_qs, unquote, urlparse

from ..gui_middleware import GuiApplicationService
from ..gui_middleware.application_service import build_application
from ..gui_middleware.errors import GuiMiddlewareError
from ..gui_middleware.wire_contracts import (
    COMMAND_REQUEST_TYPES,
    CreateOutlineEditProposalRequest,
    CreateProjectRequest,
    ExactImportConfirmationRequest,
    ProposalAnalysisRequest,
    ProposalProviderConfigRequest,
    ScopedCommandRequest,
    SplitKnowledgeProposalDocumentRequest,
    UpdateKnowledgeProposalRequest,
    UpdateOutlineProposalRequest,
    SubmitAuthorEditRequest,
    SaveEditorWorkspaceRequest,
    DiscardEditorWorkspaceRequest,
    as_kwargs,
    parse_wire_contract,
)
from ..knowledge.errors import KnowledgeError
from ..knowledge_middleware.contracts import LogicalScopeRequest
from ..outline_middleware import OutlineMiddlewareError, OutlineScope
from ..project_lifecycle import ProjectLifecycleError
from ..runtime import RuntimeOrchestratorError
from ..runtime_service import codex_runtime_service
from ..upload_intake import MAX_UPLOAD_BYTES, UploadIntakeError


MAX_BODY_BYTES = 1_000_000
MAX_MULTIPART_BYTES = MAX_UPLOAD_BYTES + 256 * 1024
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _logical(value: str) -> str:
    decoded = unquote(value)
    if not SAFE_ID.fullmatch(decoded) or ".." in decoded:
        raise GuiMiddlewareError("INVALID_LOGICAL_ID", "请求包含无效的逻辑标识。")
    return decoded


class GuiApiServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], app: GuiApplicationService, static_root: Path) -> None:
        host, _ = address
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Novel GUI API must bind to loopback only")
        self.app = app
        self.static_root = static_root.resolve()
        self.session_token = secrets.token_urlsafe(32)
        self.observed_snapshots: dict[str, dict[str, Any]] = {}
        super().__init__(address, GuiRequestHandler)


class GuiRequestHandler(BaseHTTPRequestHandler):
    server: GuiApiServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        # Avoid echoing query strings, paths to raw artifacts, or request bodies.
        print(f"[novel-gui] {self.command} {urlparse(self.path).path} -> {args[1] if len(args) > 1 else '-'}")

    def _headers(self, *, content_type: str, length: int, set_session: bool = False) -> None:
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store" if content_type.startswith("application/json") else "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; font-src 'self'",
        )
        if set_session:
            self.send_header("Set-Cookie", f"novel_gui_session={self.server.session_token}; HttpOnly; SameSite=Strict; Path=/")

    def _json(self, status: int, value: Mapping[str, Any]) -> None:
        data = json.dumps(dict(value), ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
        self.send_response(status)
        self._headers(content_type="application/json; charset=utf-8", length=len(data))
        self.end_headers()
        self.wfile.write(data)

    def _error(self, status: int, exc: Exception, **scope: Any) -> None:
        presented = self.server.app.present_error(exc, **scope)
        self._json(status, {"error": presented})

    @staticmethod
    def _gui_error_status(exc: GuiMiddlewareError) -> HTTPStatus:
        if exc.code == "DEVELOPER_MODE_REQUIRED":
            return HTTPStatus.FORBIDDEN
        return HTTPStatus.CONFLICT if exc.recoverable else HTTPStatus.BAD_REQUEST

    @staticmethod
    def _scope_request(value: Mapping[str, Any]) -> dict[str, str]:
        raw = value.get("target_scope", value)
        if not isinstance(raw, Mapping):
            raise GuiMiddlewareError("INVALID_REQUEST", "target_scope must be an object.")
        result = {
            "kind": str(raw.get("kind", "story")),
            "story_id": str(raw.get("story_id", "")),
            "timeline_id": str(raw.get("timeline_id", "")),
        }
        for key in ("story_id", "timeline_id"):
            if result[key]:
                result[key] = _logical(result[key])
        return result

    def _outline_scope(self, value: Mapping[str, Any]) -> OutlineScope:
        return self.server.app.outlines.resolve_scope(self._scope_request(value))

    def _knowledge_scope(self, value: Mapping[str, Any]):
        scope = self._scope_request(value)
        return self.server.app.knowledge.scope_guard.resolve(LogicalScopeRequest(**scope))

    def _scoped_wire_body(self, value: Mapping[str, Any]) -> dict[str, Any]:
        """Normalize legacy top-level scope fields into the frozen wire DTO."""
        result = {
            key: item for key, item in value.items()
            if key not in {"target_scope", "kind", "story_id", "timeline_id"}
        }
        result["target_scope"] = self._scope_request(value)
        return result

    @staticmethod
    def _knowledge_error(exc: KnowledgeError) -> dict[str, Any]:
        # Preserve the domain code while keeping paths, journals and transaction internals out of product responses.
        code = (
            "PROPOSAL_BACKEND_UNAVAILABLE"
            if exc.code == "KNOWLEDGE_EXECUTOR_UNAVAILABLE"
            else exc.code
        )
        details = {}
        conflicts = (exc.details or {}).get("structural_conflicts")
        if conflicts:
            details["structural_conflicts"] = conflicts
        return {"code": code, "message": str(exc), "details": details}

    @staticmethod
    def _outline_error(exc: OutlineMiddlewareError) -> dict[str, Any]:
        code = (
            "PROPOSAL_BACKEND_UNAVAILABLE"
            if exc.code == "OUTLINE_EXECUTOR_UNAVAILABLE"
            else exc.code
        )
        return {"code": code, "message": str(exc), "details": dict(exc.details)}

    def _host_allowed(self) -> bool:
        host = self.headers.get("Host", "").split(":", 1)[0].strip("[]").lower()
        return host in {"127.0.0.1", "localhost", "::1"}

    def _session_allowed(self) -> bool:
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        value = cookie.get("novel_gui_session")
        return bool(value and secrets.compare_digest(value.value, self.server.session_token))

    def _origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        parsed = urlparse(origin)
        return parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"} and parsed.port == self.server.server_port

    def _require_api_access(self, *, mutation: bool = False) -> bool:
        if not self._host_allowed() or not self._session_allowed():
            self._json(HTTPStatus.FORBIDDEN, {"error": {"code": "LOCAL_SESSION_REQUIRED", "message": "请从本地 Novel GUI 打开此页面。"}})
            return False
        if mutation and (not self._origin_allowed() or self.headers.get("X-Requested-With") != "NovelGUI"):
            self._json(HTTPStatus.FORBIDDEN, {"error": {"code": "ORIGIN_REJECTED", "message": "请求来源未通过本地安全检查。"}})
            return False
        return True

    def _body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise GuiMiddlewareError("INVALID_REQUEST", "请求长度无效。") from exc
        if length <= 0 or length > MAX_BODY_BYTES:
            raise GuiMiddlewareError("INVALID_REQUEST", "请求为空或超过大小限制。")
        try:
            value = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GuiMiddlewareError("INVALID_REQUEST", "请求不是有效 JSON。") from exc
        if not isinstance(value, Mapping):
            raise GuiMiddlewareError("INVALID_REQUEST", "请求必须是 JSON object。")
        return dict(value)

    def _multipart_upload(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise UploadIntakeError("UPLOAD_RECEIVE_FAILED") from exc
        if length <= 0:
            raise UploadIntakeError("UPLOAD_RECEIVE_FAILED")
        if length > MAX_MULTIPART_BYTES:
            raise UploadIntakeError("UPLOAD_TOO_LARGE")
        content_type = self.headers.get("Content-Type", "")
        if not content_type.lower().startswith("multipart/form-data;"):
            raise UploadIntakeError("UPLOAD_RECEIVE_FAILED")
        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise UploadIntakeError("UPLOAD_RECEIVE_FAILED")
            message = BytesParser(policy=policy.default).parsebytes(
                f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("ascii") + raw
            )
        except Exception as exc:
            raise UploadIntakeError("UPLOAD_RECEIVE_FAILED") from exc
        if not message.is_multipart():
            raise UploadIntakeError("UPLOAD_RECEIVE_FAILED")
        fields: dict[str, str] = {}
        file_value: tuple[str, str, bytes] | None = None
        for part in message.iter_parts():
            name = part.get_param("name", header="content-disposition")
            if not name:
                continue
            payload = part.get_payload(decode=True) or b""
            filename = part.get_filename()
            if filename is not None:
                if file_value is not None:
                    raise UploadIntakeError("UPLOAD_RECEIVE_FAILED")
                file_value = (filename, part.get_content_type(), payload)
            else:
                try:
                    fields[str(name)] = payload.decode(part.get_content_charset() or "utf-8")
                except (LookupError, UnicodeDecodeError) as exc:
                    raise UploadIntakeError("UPLOAD_ENCODING_INVALID") from exc
        if file_value is None:
            raise UploadIntakeError("UPLOAD_RECEIVE_FAILED")
        filename, media_type, content = file_value
        return {
            "command_id": fields.get("command_id", ""),
            "target_scope": {
                "kind": fields.get("scope_kind", ""),
                "story_id": fields.get("story_id", ""),
                "timeline_id": fields.get("timeline_id", ""),
            },
            "upload_intent": fields.get("upload_intent", ""),
            "original_filename": filename,
            "media_type": media_type,
            "content": content,
        }

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            if not self._require_api_access():
                return
            try:
                self._route_get(parsed.path, parse_qs(parsed.query))
            except GuiMiddlewareError as exc:
                self._error(self._gui_error_status(exc), exc)
            except RuntimeOrchestratorError as exc:
                self._error(HTTPStatus.CONFLICT, exc)
            except ProjectLifecycleError as exc:
                self._json(HTTPStatus.CONFLICT if exc.recoverable else HTTPStatus.BAD_REQUEST, exc.as_dict())
            except OutlineMiddlewareError as exc:
                conflict = any(token in exc.code for token in ("STALE", "CONFLICT", "BUSY", "NOT_ALLOWED"))
                self._json(HTTPStatus.CONFLICT if conflict else HTTPStatus.BAD_REQUEST, {"error": self._outline_error(exc)})
            except KnowledgeError as exc:
                conflict = any(token in exc.code for token in ("STALE", "CONFLICT", "APPROVAL", "NOT_ALLOWED"))
                self._json(HTTPStatus.CONFLICT if conflict else HTTPStatus.BAD_REQUEST, {"error": self._knowledge_error(exc)})
            except KeyError:
                self._json(HTTPStatus.NOT_FOUND, {"error": {"code": "NOT_FOUND", "message": "Requested resource was not found."}})
            except Exception as exc:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, exc)
            return
        self._serve_static(parsed.path)

    def do_POST(self) -> None:
        if not self._require_api_access(mutation=True):
            return
        try:
            path = urlparse(self.path).path
            if path == "/api/uploads":
                self._json(HTTPStatus.CREATED, self.server.app.uploads.create_upload(**self._multipart_upload()))
            elif path == "/api/outline-imports":
                upload = self._multipart_upload()
                upload.pop("upload_intent", None)
                self._json(HTTPStatus.CREATED, self.server.app.outlines.commands.create_outline_upload(**upload))
            elif path == "/api/knowledge-imports":
                upload = self._multipart_upload()
                scope = upload.pop("target_scope")
                upload.pop("upload_intent", None)
                self._json(HTTPStatus.CREATED, self.server.app.knowledge.commands.create_upload(
                    command_id=upload["command_id"],
                    scope_kind=scope["kind"], story_id=scope["story_id"], timeline_id=scope["timeline_id"],
                    filename=upload["original_filename"], media_type=upload["media_type"], content=upload["content"],
                ))
            else:
                self._route_post(path, self._body())
        except UploadIntakeError as exc:
            self._json(HTTPStatus.CONFLICT if exc.code == "COMMAND_ID_REUSE_CONFLICT" else HTTPStatus.BAD_REQUEST, {"error": exc.as_dict()})
        except GuiMiddlewareError as exc:
            self._error(self._gui_error_status(exc), exc)
        except RuntimeOrchestratorError as exc:
            self._error(HTTPStatus.CONFLICT, exc)
        except ProjectLifecycleError as exc:
            self._json(HTTPStatus.CONFLICT if exc.recoverable else HTTPStatus.BAD_REQUEST, exc.as_dict())
        except OutlineMiddlewareError as exc:
            conflict = any(token in exc.code for token in ("STALE", "CONFLICT", "BUSY", "NOT_ALLOWED"))
            self._json(HTTPStatus.CONFLICT if conflict else HTTPStatus.BAD_REQUEST, {"error": self._outline_error(exc)})
        except KnowledgeError as exc:
            conflict = any(token in exc.code for token in ("STALE", "CONFLICT", "APPROVAL", "NOT_ALLOWED", "PUBLISH", "VERIFICATION"))
            self._json(HTTPStatus.CONFLICT if conflict else HTTPStatus.BAD_REQUEST, {"error": self._knowledge_error(exc)})
        except (TypeError, ValueError) as exc:
            self._error(HTTPStatus.BAD_REQUEST, GuiMiddlewareError("INVALID_REQUEST", str(exc)))
        except Exception as exc:
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, exc)

    def _route_get(self, path: str, query: Mapping[str, list[str]]) -> None:
        if path == "/api/health":
            self._json(HTTPStatus.OK, {"status": "ok", "schema_version": "gui-api-v1.0"})
            return
        if path == "/api/contracts":
            self._json(HTTPStatus.OK, {"schemas": self.server.app.schemas()})
            return
        if path == "/api/developer/capability":
            self._json(HTTPStatus.OK, self.server.app.diagnostics.get_capability())
            return
        if path in {"/api/proposal-provider", "/api/proposal-provider/status"}:
            self._json(HTTPStatus.OK, self.server.app.proposal_provider_status())
            return
        if path == "/api/books":
            self._json(HTTPStatus.OK, self.server.app.queries.list_books())
            return
        query_scope = {
            "kind": query.get("kind", ["story"])[0],
            "story_id": query.get("story_id", [""])[0],
            "timeline_id": query.get("timeline_id", [""])[0],
            "query": query.get("query", [""])[0],
        }
        if self._route_outline_get(path, query_scope) or self._route_knowledge_get(path, query_scope):
            return
        match = re.fullmatch(r"/api/project-initializations/([^/]+)", path)
        if match:
            self._json(HTTPStatus.OK, self.server.app.projects.queries.get_initialization(_logical(match.group(1))))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/home", path)
        if match:
            self._json(HTTPStatus.OK, self.server.app.queries.get_book_home(_logical(match.group(1))))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/chapters", path)
        if match:
            self._json(HTTPStatus.OK, self.server.app.queries.list_chapters(_logical(match.group(1)), _logical(match.group(2))))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/developer", path)
        if match:
            self._json(HTTPStatus.OK, self.server.app.diagnostics.get_overview(_logical(match.group(1)), _logical(match.group(2))))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/tasks/([^/]+)/developer/modules/([^/]+)", path)
        if match:
            story_id, timeline_id, task_id, module_id = (_logical(match.group(index)) for index in range(1, 5))
            self._json(HTTPStatus.OK, self.server.app.diagnostics.get_module(story_id, timeline_id, task_id, module_id))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/tasks/([^/]+)/developer/artifacts/([^/]+)", path)
        if match:
            story_id, timeline_id, task_id, artifact_id = (_logical(match.group(index)) for index in range(1, 5))
            self._json(HTTPStatus.OK, self.server.app.diagnostics.get_raw_artifact(story_id, timeline_id, task_id, artifact_id))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/chapters/(\d+)/(\d+)", path)
        if match:
            selected = query.get("selected_task_id", [None])[0]
            scene_value = query.get("scene", [None])[0]
            scene = int(scene_value) if scene_value is not None else None
            self._json(HTTPStatus.OK, self.server.app.queries.get_chapter_workspace(
                _logical(match.group(1)), _logical(match.group(2)), int(match.group(3)), int(match.group(4)),
                scene=scene,
                selected_task_id=_logical(selected) if selected else None,
            ))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/chapters/(\d+)/(\d+)/canonical-content", path)
        if match:
            self._json(HTTPStatus.OK, self.server.app.queries.get_canonical_content(
                _logical(match.group(1)), _logical(match.group(2)), int(match.group(3)), int(match.group(4)),
            ))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/tasks/([^/]+)/(snapshot|review|revision|approval|author-edit|writeback|developer|events)", path)
        if match:
            story_id, timeline_id, task_id, view = (_logical(match.group(index)) for index in range(1, 5))
            methods: dict[str, Callable[..., Mapping[str, Any]]] = {
                "snapshot": self.server.app.queries.get_task_snapshot,
                "review": self.server.app.queries.get_review_view,
                "revision": self.server.app.queries.get_revision_view,
                "approval": self.server.app.queries.get_approval_view,
                "author-edit": self.server.app.queries.get_author_edit_view,
                "writeback": self.server.app.queries.get_writeback_view,
                "developer": self.server.app.diagnostics.get_developer_snapshot,
            }
            if view == "events":
                current_view = self.server.app.queries.get_task_snapshot(story_id, timeline_id, task_id)
                current = {**current_view, "identity": {"story_id": story_id, "timeline_id": timeline_id}}
                previous = self.server.observed_snapshots.get(task_id)
                after = query.get("after_token", [None])[0]
                event = None if after == current.get("snapshot_token") else self.server.app.events.observe(previous, current)
                self.server.observed_snapshots[task_id] = current
                self._json(HTTPStatus.OK, {"snapshot_token": current.get("snapshot_token"), "event": event})
            else:
                self._json(HTTPStatus.OK, methods[view](story_id, timeline_id, task_id))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/tasks/([^/]+)/editor-workspace", path)
        if match:
            story_id, timeline_id, task_id = (_logical(match.group(index)) for index in range(1, 4))
            self._json(HTTPStatus.OK, self.server.app.editor_workspace.get(story_id, timeline_id, task_id))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/tasks/([^/]+)/content/([^/]+)", path)
        if match:
            story_id, timeline_id, task_id, artifact_id = (_logical(match.group(index)) for index in range(1, 5))
            self._json(HTTPStatus.OK, self.server.app.queries.get_content(story_id, timeline_id, task_id, artifact_id))
            return
        raise GuiMiddlewareError("ROUTE_NOT_FOUND", "请求的 GUI API 不存在。")

    def _route_outline_get(self, path: str, query_scope: Mapping[str, Any]) -> bool:
        if path == "/api/outlines/formal":
            scope = self._outline_scope(query_scope)
            self._json(HTTPStatus.OK, self.server.app.outlines.queries.get_formal_outline(scope))
            return True
        match = re.fullmatch(r"/api/outline-imports/([^/]+)(?:/(proposal|preview|result))?", path)
        if not match:
            return False
        import_id = _logical(match.group(1))
        scope = self._outline_scope(query_scope)
        view = match.group(2) or "snapshot"
        methods = {
            "snapshot": self.server.app.outlines.queries.get_outline_import_snapshot,
            "proposal": self.server.app.outlines.queries.get_outline_import_proposal,
            "preview": self.server.app.outlines.queries.get_outline_import_preview,
            "result": self.server.app.outlines.queries.get_outline_import_result,
        }
        self._json(HTTPStatus.OK, methods[view](import_id, scope))
        return True

    def _route_knowledge_get(self, path: str, query_scope: Mapping[str, Any]) -> bool:
        match = re.fullmatch(r"/api/knowledge-imports/([^/]+)(?:/(proposal|validation|preview|result))?", path)
        if match:
            import_id = _logical(match.group(1))
            scope = self._knowledge_scope(query_scope)
            view = match.group(2) or "snapshot"
            methods = {
                "snapshot": self.server.app.knowledge.queries.get_import_snapshot,
                "proposal": self.server.app.knowledge.queries.get_import_proposal,
                "validation": self.server.app.knowledge.queries.get_import_validation,
                "preview": self.server.app.knowledge.queries.get_import_preview,
                "result": self.server.app.knowledge.queries.get_publish_result,
            }
            self._json(HTTPStatus.OK, methods[view](import_id, scope))
            return True
        if path == "/api/knowledge-imports":
            scope = self._knowledge_scope(query_scope)
            self._json(HTTPStatus.OK, {"imports": self.server.app.knowledge.queries.list_imports(scope)})
            return True
        if path == "/api/knowledge/library":
            scope = self._knowledge_scope(query_scope)
            self._json(HTTPStatus.OK, {"documents": self.server.app.knowledge.queries.get_document_library(scope)})
            return True
        if path == "/api/knowledge/retrieval-test":
            scope = self._knowledge_scope(query_scope)
            self._json(
                HTTPStatus.OK,
                self.server.app.knowledge.queries.test_retrieval(query_scope.get("query", ""), scope),
            )
            return True
        detail = re.fullmatch(r"/api/knowledge/documents/([^/]+)", path)
        if not detail:
            return False
        scope = self._knowledge_scope(query_scope)
        self._json(HTTPStatus.OK, self.server.app.knowledge.queries.get_document_detail(scope, _logical(detail.group(1))))
        return True

    def _route_outline_post(self, path: str, body: Mapping[str, Any]) -> bool:
        if path == "/api/outline-imports/from-formal":
            request = parse_wire_contract(CreateOutlineEditProposalRequest, self._scoped_wire_body(body))
            payload = as_kwargs(request)
            scope = self._outline_scope(payload)
            result = self.server.app.outlines.commands.create_outline_edit_proposal(
                command_id=payload["command_id"],
                scope=scope,
                expected_outline_snapshot_token=payload["expected_outline_snapshot_token"],
            )
            self._json(HTTPStatus.CREATED, result)
            return True
        match = re.fullmatch(r"/api/outline-imports/([^/]+)/(analyze|retry|proposal|validate|confirm|cancel)", path)
        if not match:
            return False
        import_id, action = _logical(match.group(1)), match.group(2)
        contract_type = (
            UpdateOutlineProposalRequest if action == "proposal"
            else ExactImportConfirmationRequest if action == "confirm"
            else ProposalAnalysisRequest if action in {"analyze", "retry"}
            else ScopedCommandRequest
        )
        request = parse_wire_contract(contract_type, self._scoped_wire_body(body))
        payload = as_kwargs(request)
        scope = self._outline_scope(payload)
        command_id = payload["command_id"]
        if action == "analyze":
            result = self.server.app.outlines.commands.analyze_outline_import(
                import_id,
                command_id=command_id,
                scope=scope,
                expected_snapshot_token=payload["expected_snapshot_token"],
            )
        elif action == "retry":
            result = self.server.app.outlines.commands.retry_analysis(
                import_id,
                command_id=command_id,
                scope=scope,
                expected_snapshot_token=payload["expected_snapshot_token"],
            )
        elif action == "proposal":
            result = self.server.app.outlines.commands.update_outline_proposal(
                import_id, {"documents": payload["documents"]}, command_id=command_id, scope=scope,
                expected_snapshot_token=payload["expected_snapshot_token"],
            )
        elif action == "validate":
            result = self.server.app.outlines.commands.validate_outline_proposal(import_id, command_id=command_id, scope=scope)
        elif action == "confirm":
            result = self.server.app.outlines.commands.confirm_outline_import(
                import_id, command_id=command_id, scope=scope,
                expected_snapshot_token=payload["expected_snapshot_token"],
                approved_plan_sha256=payload["approved_plan_sha256"],
                documents=payload["documents"],
            )
        else:
            result = self.server.app.outlines.commands.cancel_outline_import(import_id, command_id=command_id, scope=scope)
        self._json(HTTPStatus.ACCEPTED, result)
        return True

    def _route_knowledge_post(self, path: str, body: Mapping[str, Any]) -> bool:
        match = re.fullmatch(
            r"/api/knowledge-imports/([^/]+)/(analyze|retry|proposal|split|validate|repair|confirm-reference|approve|cancel)", path,
        )
        if not match:
            return False
        import_id, action = _logical(match.group(1)), match.group(2)
        contract_type = (
            UpdateKnowledgeProposalRequest if action == "proposal"
            else SplitKnowledgeProposalDocumentRequest if action == "split"
            else ExactImportConfirmationRequest if action in {"confirm-reference", "approve"}
            else ProposalAnalysisRequest if action in {"analyze", "retry"}
            else ScopedCommandRequest
        )
        request = parse_wire_contract(contract_type, self._scoped_wire_body(body))
        payload = as_kwargs(request)
        scope = self._knowledge_scope(payload)
        command_id = payload["command_id"]
        if action == "analyze":
            result = self.server.app.knowledge.commands.analyze_import(
                import_id,
                command_id=command_id,
                expected_snapshot_token=payload["expected_snapshot_token"],
                scope=scope,
            )
        elif action == "retry":
            result = self.server.app.knowledge.commands.retry_analysis(
                import_id,
                command_id=command_id,
                expected_snapshot_token=payload["expected_snapshot_token"],
                scope=scope,
            )
        elif action == "proposal":
            result = self.server.app.knowledge.commands.update_proposal(
                import_id, {"documents": payload["documents"]}, command_id=command_id, scope=scope,
                expected_snapshot_token=payload["expected_snapshot_token"],
            )
        elif action == "split":
            result = self.server.app.knowledge.commands.split_proposal_document(
                import_id,
                proposal_document_id=payload["proposal_document_id"],
                split_offset=payload["split_offset"],
                command_id=command_id,
                scope=scope,
                expected_snapshot_token=payload["expected_snapshot_token"],
            )
        elif action == "validate":
            result = self.server.app.knowledge.commands.validate_proposal(import_id, command_id=command_id, scope=scope)
        elif action == "repair":
            result = self.server.app.knowledge.commands.repair_structural_conflicts(
                import_id, command_id=command_id, scope=scope,
            )
        elif action == "confirm-reference":
            result = self.server.app.knowledge.commands.confirm_reference_import(
                import_id, command_id=command_id, scope=scope,
                expected_snapshot_token=payload["expected_snapshot_token"],
                approved_plan_sha256=payload["approved_plan_sha256"], documents=payload["documents"],
            )
        elif action == "approve":
            result = self.server.app.knowledge.commands.approve_knowledge_publish(
                import_id, command_id=command_id, scope=scope,
                expected_snapshot_token=payload["expected_snapshot_token"],
                approved_plan_sha256=payload["approved_plan_sha256"], documents=payload["documents"],
            )
        else:
            result = self.server.app.knowledge.commands.cancel_import(import_id, command_id=command_id, scope=scope)
        self._json(HTTPStatus.ACCEPTED, result)
        return True

    def _route_post(self, path: str, body: Mapping[str, Any]) -> None:
        if path in {"/api/proposal-provider/test", "/api/proposal-provider/configure"}:
            request = parse_wire_contract(ProposalProviderConfigRequest, body)
            payload = as_kwargs(request)
            if path.endswith("/test"):
                result = self.server.app.test_proposal_connection(**payload)
            else:
                result = self.server.app.configure_proposal_provider(**payload)
            # Provider rejection is an expected test/configuration result, not
            # a transport failure; keep its safe diagnostic body visible to the GUI.
            self._json(HTTPStatus.OK, result)
            return
        if path == "/api/projects":
            if "project" not in body:
                # Preserve Project Lifecycle as the authority for semantic request validity.
                self._json(HTTPStatus.ACCEPTED, self.server.app.projects.commands.create_project(body))
                return
            request = parse_wire_contract(CreateProjectRequest, body)
            self._json(HTTPStatus.ACCEPTED, self.server.app.projects.commands.create_project(as_kwargs(request)))
            return
        if self._route_outline_post(path, body) or self._route_knowledge_post(path, body):
            return
        retry = re.fullmatch(r"/api/project-initializations/([^/]+)/retry", path)
        if retry:
            self._json(
                HTTPStatus.ACCEPTED,
                self.server.app.projects.commands.retry_initialization(_logical(retry.group(1))),
            )
            return
        author_edit = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/tasks/([^/]+)/author-edits", path)
        if author_edit:
            story_id, timeline_id, task_id = (_logical(author_edit.group(index)) for index in range(1, 4))
            request = parse_wire_contract(SubmitAuthorEditRequest, {
                **body, "story_id": story_id, "timeline_id": timeline_id, "task_id": task_id,
            })
            kwargs = as_kwargs(request)
            result = self.server.app.editor_workspace.submit(**kwargs)
            self._json(HTTPStatus.ACCEPTED, result)
            return
        workspace_action = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/tasks/([^/]+)/editor-workspace/(autosave|discard)", path)
        if workspace_action:
            story_id, timeline_id, task_id = (_logical(workspace_action.group(index)) for index in range(1, 4))
            action = workspace_action.group(4)
            contract = SaveEditorWorkspaceRequest if action == "autosave" else DiscardEditorWorkspaceRequest
            request = parse_wire_contract(contract, body)
            method = self.server.app.editor_workspace.save if action == "autosave" else self.server.app.editor_workspace.discard
            self._json(HTTPStatus.OK, method(story_id, timeline_id, task_id, **as_kwargs(request)))
            return
        match = re.fullmatch(r"/api/commands/(start_chapter|resume_task|cancel_task|retry_task|authorize_revision|approve_draft|submit_author_edit)", path)
        if not match:
            raise GuiMiddlewareError("ROUTE_NOT_FOUND", "请求的 GUI Command 不存在。")
        command = match.group(1)
        request = parse_wire_contract(COMMAND_REQUEST_TYPES[command], body)
        kwargs = as_kwargs(request)
        result = getattr(self.server.app.commands, command)(**kwargs)
        self._json(HTTPStatus.ACCEPTED, result)

    def _serve_static(self, request_path: str) -> None:
        if not self._host_allowed():
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        relative = request_path.lstrip("/") or "index.html"
        target = (self.server.static_root / relative).resolve()
        try:
            target.relative_to(self.server.static_root)
        except ValueError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if not target.is_file():
            target = self.server.static_root / "index.html"
        if not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "GUI build not found")
            return
        data = target.read_bytes()
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "application/json"}:
            content_type += "; charset=utf-8"
        self.send_response(HTTPStatus.OK)
        self._headers(content_type=content_type, length=len(data), set_session=target.name == "index.html")
        self.end_headers()
        self.wfile.write(data)


def create_server(*, host: str, port: int, app: GuiApplicationService, static_root: Path) -> GuiApiServer:
    return GuiApiServer((host, port), app, static_root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve the local Novel GUI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--library-root", type=Path, default=Path("novel-rag"))
    parser.add_argument("--index-root", type=Path, default=Path("novel-rag/index"))
    parser.add_argument("--workspace-root", type=Path, default=Path.cwd())
    parser.add_argument("--static-root", type=Path, default=Path("gui/dist"))
    parser.add_argument("--developer-mode", action="store_true")
    args = parser.parse_args(argv)
    runtime = codex_runtime_service(args.library_root, args.index_root, workspace_root=args.workspace_root)
    app = build_application(
        args.library_root,
        runtime,
        workspace_root=args.workspace_root,
        developer_mode=args.developer_mode,
        index_root=args.index_root,
    )
    server = create_server(host=args.host, port=args.port, app=app, static_root=args.static_root)
    print(f"Novel GUI: http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
