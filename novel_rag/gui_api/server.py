from __future__ import annotations

import argparse
import json
import mimetypes
import re
import secrets
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import parse_qs, unquote, urlparse

from ..gui_middleware import GuiApplicationService
from ..gui_middleware.errors import GuiMiddlewareError
from ..runtime import RuntimeOrchestratorError
from ..runtime_service import codex_runtime_service


MAX_BODY_BYTES = 1_000_000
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

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            if not self._require_api_access():
                return
            try:
                self._route_get(parsed.path, parse_qs(parsed.query))
            except GuiMiddlewareError as exc:
                self._error(HTTPStatus.CONFLICT if exc.recoverable else HTTPStatus.BAD_REQUEST, exc)
            except RuntimeOrchestratorError as exc:
                self._error(HTTPStatus.CONFLICT, exc)
            except Exception as exc:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, exc)
            return
        self._serve_static(parsed.path)

    def do_POST(self) -> None:
        if not self._require_api_access(mutation=True):
            return
        try:
            self._route_post(urlparse(self.path).path, self._body())
        except GuiMiddlewareError as exc:
            self._error(HTTPStatus.CONFLICT if exc.recoverable else HTTPStatus.BAD_REQUEST, exc)
        except RuntimeOrchestratorError as exc:
            self._error(HTTPStatus.CONFLICT, exc)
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
        if path == "/api/books":
            self._json(HTTPStatus.OK, self.server.app.queries.list_books())
            return
        match = re.fullmatch(r"/api/books/([^/]+)/home", path)
        if match:
            self._json(HTTPStatus.OK, self.server.app.queries.get_book_home(_logical(match.group(1))))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/chapters", path)
        if match:
            self._json(HTTPStatus.OK, self.server.app.queries.list_chapters(_logical(match.group(1)), _logical(match.group(2))))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/chapters/(\d+)/(\d+)", path)
        if match:
            selected = query.get("selected_task_id", [None])[0]
            self._json(HTTPStatus.OK, self.server.app.queries.get_chapter_workspace(
                _logical(match.group(1)), _logical(match.group(2)), int(match.group(3)), int(match.group(4)),
                selected_task_id=_logical(selected) if selected else None,
            ))
            return
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/tasks/([^/]+)/(snapshot|review|revision|approval|writeback|developer|events)", path)
        if match:
            story_id, timeline_id, task_id, view = (_logical(match.group(index)) for index in range(1, 5))
            methods: dict[str, Callable[..., Mapping[str, Any]]] = {
                "snapshot": self.server.app.queries.get_task_snapshot,
                "review": self.server.app.queries.get_review_view,
                "revision": self.server.app.queries.get_revision_view,
                "approval": self.server.app.queries.get_approval_view,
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
        match = re.fullmatch(r"/api/books/([^/]+)/timelines/([^/]+)/tasks/([^/]+)/content/([^/]+)", path)
        if match:
            story_id, timeline_id, task_id, artifact_id = (_logical(match.group(index)) for index in range(1, 5))
            self._json(HTTPStatus.OK, self.server.app.queries.get_content(story_id, timeline_id, task_id, artifact_id))
            return
        raise GuiMiddlewareError("ROUTE_NOT_FOUND", "请求的 GUI API 不存在。")

    def _route_post(self, path: str, body: Mapping[str, Any]) -> None:
        match = re.fullmatch(r"/api/commands/(start_chapter|resume_task|cancel_task|retry_task|authorize_revision|approve_draft)", path)
        if not match:
            raise GuiMiddlewareError("ROUTE_NOT_FOUND", "请求的 GUI Command 不存在。")
        command = match.group(1)
        allowed: dict[str, tuple[str, ...]] = {
            "start_chapter": ("command_id", "story_id", "timeline_id", "volume", "chapter", "task_id", "scene"),
            "resume_task": ("command_id", "story_id", "timeline_id", "task_id"),
            "cancel_task": ("command_id", "story_id", "timeline_id", "task_id"),
            "retry_task": ("command_id", "story_id", "timeline_id", "task_id", "stage"),
            "authorize_revision": ("command_id", "story_id", "timeline_id", "task_id", "snapshot_token", "draft_sha256", "revision_plan_sha256", "authorized_action_ids"),
            "approve_draft": ("command_id", "story_id", "timeline_id", "task_id", "snapshot_token", "revised_draft_sha256"),
        }
        kwargs = {key: body[key] for key in allowed[command] if key in body}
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
    app = GuiApplicationService(args.library_root, runtime, developer_mode=args.developer_mode)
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
