"""Internal tool representation produced by the OpenAPI generator."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

ParamLocation = Literal["path", "query", "header"]


@dataclass(frozen=True)
class ParamSpec:
    prop: str  # property name in the tool input schema
    wire_name: str  # name sent upstream
    location: ParamLocation
    required: bool
    style: str = "form"
    explode: bool = True


@dataclass(frozen=True)
class BodySpec:
    content_type: Literal["application/json", "application/x-www-form-urlencoded"]
    required: bool


@dataclass
class ToolDefinition:
    name: str
    api_id: str
    method: str
    path_template: str
    title: str | None
    description: str
    input_schema: dict[str, Any]
    annotations: dict[str, Any]
    params: list[ParamSpec]
    body: BodySpec | None
    operation_id: str | None = None
    summary: str | None = None
    tags: list[str] = field(default_factory=list)
    read_only: bool = False
    max_tool_output_chars: int | None = None
    security: list[dict[str, Any]] = field(default_factory=list)  # informational only

    def summary_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "api": self.api_id,
            "method": self.method,
            "path": self.path_template,
            "title": self.title,
            "read_only": self.read_only,
        }

    def to_golden(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "method": self.method,
            "path": self.path_template,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.input_schema,
            "annotations": self.annotations,
            "params": [p.__dict__ for p in self.params],
            "body": self.body.__dict__ if self.body else None,
        }
