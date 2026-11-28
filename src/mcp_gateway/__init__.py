"""MCP Gateway: OpenAPI-driven, policy-enforced remote MCP server."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("mcp-gateway")
except PackageNotFoundError:  # pragma: no cover
    __version__ = "0.0.0"
