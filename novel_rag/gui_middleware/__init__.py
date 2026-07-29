"""Transport-neutral GUI application boundary for Novel RAG."""

from .application_service import GuiApplicationService
from .errors import GuiMiddlewareError

__all__ = ["GuiApplicationService", "GuiMiddlewareError"]

