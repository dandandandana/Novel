"""Product interaction adapter around the authoritative Outline Core."""

from .application_service import OutlineApplicationService
from .contracts import OutlineImportState, OutlineMiddlewareError, OutlineScope

__all__ = ["OutlineApplicationService", "OutlineImportState", "OutlineMiddlewareError", "OutlineScope"]
