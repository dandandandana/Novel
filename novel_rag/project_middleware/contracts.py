from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class ProjectInitializationView:
    schema_version: str = "project-middleware-v0.1"
    initialization_id: str = ""
    command_id: str = ""
    story_id: str = ""
    timeline_id: str = ""
    title: str = ""
    description: str = ""
    state: str = "CREATED"
    current_step: str = "request_recorded"
    failure: dict[str, Any] | None = None
    verification: dict[str, bool] = field(default_factory=dict)
    capabilities: dict[str, bool] = field(default_factory=dict)
    retry_allowed: bool = False
    user_message: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)
