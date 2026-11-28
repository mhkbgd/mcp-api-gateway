"""Tool naming rules (spec 7.2)."""

from __future__ import annotations

import hashlib
import re

TOOL_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
MAX_TOOL_NAME = 64


def snake_case(value: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    s = re.sub(r"[^A-Za-z0-9]+", "_", s)
    return re.sub(r"_+", "_", s).strip("_").lower()


def slug_method_path(method: str, path: str) -> str:
    return snake_case(f"{method.lower()}_{path}")


def api_prefix(api_id: str) -> str:
    return api_id.replace("-", "_")


def operation_name(*, override: str | None, operation_id: str | None, method: str, path: str) -> str:
    if override:
        return override.replace("-", "_")
    if operation_id:
        name = snake_case(operation_id)
        if name:
            return name
    return slug_method_path(method, path) or method.lower()


def tool_name(api_id: str, op_name: str, separator: str = "__") -> str:
    name = f"{api_prefix(api_id)}{separator}{op_name}".replace("-", "_")
    name = re.sub(r"[^a-zA-Z0-9_-]", "_", name)
    if len(name) > MAX_TOOL_NAME:
        digest = hashlib.sha256(name.encode()).hexdigest()[:6]
        name = f"{name[: MAX_TOOL_NAME - 7]}_{digest}"
    assert TOOL_NAME_RE.match(name), name
    return name
