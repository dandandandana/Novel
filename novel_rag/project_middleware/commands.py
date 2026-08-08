from __future__ import annotations

from typing import Any, Mapping

from ..project_lifecycle import ProjectLifecycleService
from .presentation import present_initialization


class ProjectCommandGateway:
    def __init__(self, lifecycle: ProjectLifecycleService) -> None:
        self.lifecycle = lifecycle

    def create_project(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return present_initialization(self.lifecycle.create(request))

    def retry_initialization(self, initialization_id: str) -> dict[str, Any]:
        return present_initialization(self.lifecycle.retry(initialization_id))
