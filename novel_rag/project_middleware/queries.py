from __future__ import annotations

from ..project_lifecycle import ProjectLifecycleService
from .presentation import present_initialization


class ProjectQueryService:
    def __init__(self, lifecycle: ProjectLifecycleService) -> None:
        self.lifecycle = lifecycle

    def get_initialization(self, initialization_id: str) -> dict[str, object]:
        return present_initialization(self.lifecycle.get(initialization_id))
