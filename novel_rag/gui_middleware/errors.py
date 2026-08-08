from __future__ import annotations

from typing import Any, Mapping


class GuiMiddlewareError(RuntimeError):
    def __init__(self, code: str, message: str, *, recoverable: bool = False, details: Mapping[str, Any] | None = None) -> None:
        self.code = code
        self.recoverable = recoverable
        self.details = dict(details or {})
        super().__init__(message)

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": str(self),
            "recoverable": self.recoverable,
            "details": dict(self.details),
        }

