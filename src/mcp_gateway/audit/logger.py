"""Structured JSON logging: application logs ("log_type": "app") and audit records ("log_type": "mcp_audit").

Defense in depth against secret leaks:
  * audit records never contain tokens, cookies, Authorization headers or upstream URLs with query strings;
  * argument logging (opt-in) redacts configured keys;
  * every secret value resolved by a SecretProvider is registered here and scrubbed from ALL log output.
"""

from __future__ import annotations

import json
import logging
import sys
import threading
from datetime import UTC, datetime
from typing import Any, TextIO

REDACTED = "[REDACTED]"
_secret_values: set[str] = set()
_lock = threading.Lock()


def register_secret_value(value: str) -> None:
    if value and len(value) >= 4:
        with _lock:
            _secret_values.add(value)


def scrub(text: str) -> str:
    if not _secret_values:
        return text
    for v in sorted(_secret_values, key=len, reverse=True):
        if v in text:
            text = text.replace(v, REDACTED)
    return text


def redact(obj: Any, keys: list[str]) -> Any:
    lowered = [k.lower() for k in keys]
    if isinstance(obj, dict):
        return {k: (REDACTED if any(r in str(k).lower() for r in lowered) else redact(v, keys)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v, keys) for v in obj]
    return obj


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, Any] = {
            "log_type": "app",
            "ts": _now(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        extra = getattr(record, "data", None)
        if isinstance(extra, dict):
            data.update(extra)
        if record.exc_info:
            data["exc"] = self.formatException(record.exc_info)
        return scrub(json.dumps(data, default=str, ensure_ascii=False))


def setup_logging(level: str = "INFO", stream: TextIO | None = None) -> None:
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for noisy in ("httpx", "httpx2", "azure", "mcp.server.streamable_http", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


class AuditLogger:
    """Writes one JSON line per tool call to stdout (collected by ACA into Log Analytics)."""

    def __init__(self, *, log_arguments: bool, redact_keys: list[str], stream: TextIO | None = None):
        self.log_arguments = log_arguments
        self.redact_keys = redact_keys
        self._stream = stream

    def emit(self, record: dict[str, Any]) -> None:
        if "arguments" in record:
            record["arguments"] = redact(record["arguments"], self.redact_keys) if self.log_arguments else None
        line = scrub(json.dumps({"log_type": "mcp_audit", "ts": _now(), **record}, default=str, ensure_ascii=False))
        stream = self._stream or sys.stdout
        stream.write(line + "\n")
        stream.flush()
