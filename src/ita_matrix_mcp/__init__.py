"""ITA Matrix MCP server package."""

from __future__ import annotations

import os
from importlib.metadata import PackageNotFoundError, version


def get_version() -> str:
    """Return the build version (e.g. git commit SHA in Docker), falling back to package metadata."""

    build_version = os.environ.get("ITA_MATRIX_BUILD_VERSION", "").strip()
    if build_version:
        return build_version
    try:
        return version("ita-matrix-mcp")
    except PackageNotFoundError:
        return "dev"


__version__ = get_version()

from .server import create_server, mcp  # noqa: E402

__all__ = ["__version__", "create_server", "get_version", "mcp"]
