"""ITA Matrix MCP server package."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("ita-matrix-mcp")
except PackageNotFoundError:
    __version__ = "0.2.0"

from .server import create_server, mcp

__all__ = ["__version__", "create_server", "mcp"]
