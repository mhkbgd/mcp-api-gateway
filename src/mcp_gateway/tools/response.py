"""Convert an upstream response into an MCP CallToolResult (spec 7.4)."""

from __future__ import annotations

import json
from typing import Any

import mcp_types as types

from mcp_gateway.tools.executor import ExecResult


def text_result(text: str, *, is_error: bool = False, meta: dict[str, Any] | None = None) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=text)], is_error=is_error, meta=meta or None
    )


def _is_json(ct: str) -> bool:
    base = ct.split(";")[0].strip().lower()
    return base == "application/json" or base.endswith("+json")


def _is_text(ct: str) -> bool:
    base = ct.split(";")[0].strip().lower()
    return base.startswith("text/") or base in ("application/xml", "application/javascript") or base.endswith("+xml")


def _truncate_chars(text: str, max_chars: int) -> tuple[str, bool]:
    if len(text) <= max_chars:
        return text, False
    return text[:max_chars] + f"\n[truncated: output exceeded {max_chars} characters]", True


def shape_response(r: ExecResult, max_chars: int) -> types.CallToolResult:
    meta = {"upstream": {"status": r.status, **r.headers}} if r.status is not None else None
    if r.outcome in ("timeout", "error") or r.status is None:
        return text_result(f"Upstream request failed: {r.error or 'unknown error'}", is_error=True, meta=meta)

    ct = r.content_type or ""
    structured: dict[str, Any] | None = None
    if r.status == 204:
        text = "OK (204 No Content)"
    elif _is_json(ct) and not r.truncated:
        try:
            parsed = json.loads(r.body)
            text = json.dumps(parsed, indent=2, ensure_ascii=False)
            if isinstance(parsed, dict) and r.status < 400:
                structured = parsed
        except ValueError:
            text = r.body.decode("utf-8", errors="replace")
    elif _is_json(ct) or _is_text(ct) or not r.body:
        text = r.body.decode("utf-8", errors="replace")
    else:
        size = r.total_bytes if r.total_bytes is not None else len(r.body)
        text = f"Binary response ({ct or 'unknown content-type'}, {size} bytes) not shown."

    if r.truncated:
        total = f"{r.total_bytes}" if r.total_bytes is not None else f"more than {len(r.body)}"
        text += f"\n[truncated: {total} bytes total]"

    if r.status >= 400:
        text, _ = _truncate_chars(f"HTTP {r.status}: {text}", min(max_chars, 4000))
        return text_result(text, is_error=True, meta=meta)

    text, cut = _truncate_chars(text, max_chars)
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=text)],
        structured_content=None if cut else structured,
        is_error=False,
        meta=meta,
    )
