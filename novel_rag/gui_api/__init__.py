"""Loopback-only transport adapter for the Novel GUI."""

from .server import GuiApiServer, create_server

__all__ = ["GuiApiServer", "create_server"]

