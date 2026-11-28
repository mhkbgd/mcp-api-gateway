"""ToolRegistry: tool name -> (ToolDefinition, ApiConfig)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import mcp_types as types

from mcp_gateway.config.loader import ConfigError, LoadedConfig
from mcp_gateway.config.models import ApiConfig
from mcp_gateway.openapi.generator import generate_tools
from mcp_gateway.openapi.loader import OpenApiError, load_openapi
from mcp_gateway.tools.definition import ToolDefinition


@dataclass(frozen=True)
class RegisteredTool:
    definition: ToolDefinition
    api: ApiConfig

    def to_mcp(self) -> types.Tool:
        d = self.definition
        return types.Tool(
            name=d.name,
            title=d.title,
            description=d.description,
            input_schema=d.input_schema,
            annotations=types.ToolAnnotations.model_validate(d.annotations),
        )


class ToolRegistry:
    def __init__(self, apis: dict[str, ApiConfig], tools: list[RegisteredTool]):
        self.apis = apis
        self._tools = {t.definition.name: t for t in tools}
        self._mcp = {name: t.to_mcp() for name, t in self._tools.items()}

    def __iter__(self) -> Iterator[RegisteredTool]:
        return iter(self._tools.values())

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    def get(self, name: str) -> RegisteredTool | None:
        return self._tools.get(name)

    def mcp_tool(self, name: str) -> types.Tool:
        return self._mcp[name]

    def names(self) -> list[str]:
        return list(self._tools)

    def for_api(self, api_id: str) -> list[RegisteredTool]:
        return [t for t in self._tools.values() if t.definition.api_id == api_id]


def build_registry(cfg: LoadedConfig) -> tuple[ToolRegistry, list[str]]:
    problems: list[str] = []
    warnings: list[str] = []
    tools: list[RegisteredTool] = []
    apis: dict[str, ApiConfig] = {}
    for loaded in cfg.apis:
        api = loaded.config
        apis[api.id] = api
        try:
            doc = load_openapi(loaded.spec_path)
            result = generate_tools(api, doc, separator=cfg.gateway.gateway.tool_name_separator)
        except (OpenApiError, OSError) as e:
            problems.extend(str(e).splitlines())
            continue
        warnings.extend(result.warnings)
        if not result.tools:
            warnings.append(f"{api.id}: no tools generated (check tools.include / tools.exclude)")
        tools.extend(RegisteredTool(t, api) for t in result.tools)
    if problems:
        raise ConfigError(problems)
    return ToolRegistry(apis, tools), warnings
