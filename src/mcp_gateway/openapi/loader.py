"""Load OpenAPI 3.0 / 3.1 documents and resolve `$ref`s (local and relative-file only)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import yaml

RECURSION_LIMIT = 3
TRUNCATED_SCHEMA: dict[str, Any] = {"type": "object", "description": "(recursive, truncated)"}


class OpenApiError(Exception):
    pass


def load_document(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    try:
        doc = json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError) as e:
        raise OpenApiError(f"{path}: cannot parse: {e}") from e
    if not isinstance(doc, dict):
        raise OpenApiError(f"{path}: not an OpenAPI document")
    return doc


def load_openapi(path: Path) -> OpenApiDocument:
    doc = load_document(path)
    if "swagger" in doc:
        raise OpenApiError(
            f"{path}: Swagger 2.0 is not supported; convert it to OpenAPI 3.x (e.g. with swagger2openapi)"
        )
    version = str(doc.get("openapi", ""))
    if not (version.startswith("3.0") or version.startswith("3.1")):
        raise OpenApiError(f"{path}: unsupported OpenAPI version {version!r} (need 3.0.x or 3.1.x)")
    if not isinstance(doc.get("paths"), dict):
        raise OpenApiError(f"{path}: document has no 'paths'")
    return OpenApiDocument(path=path.resolve(), doc=doc)


class OpenApiDocument:
    def __init__(self, path: Path, doc: dict[str, Any]):
        self.path = path
        self.doc = doc
        self.version = str(doc["openapi"])
        self.is_30 = self.version.startswith("3.0")
        self._files: dict[Path, dict[str, Any]] = {path: doc}

    # -- ref resolution ---------------------------------------------------------------------------

    def _load_file(self, p: Path) -> dict[str, Any]:
        p = p.resolve()
        if not p.is_relative_to(self.path.parent):
            raise OpenApiError(f"{self.path}: $ref outside the API folder is not allowed: {p}")
        if p not in self._files:
            self._files[p] = load_document(p)
        return self._files[p]

    def _pointer(self, doc: dict[str, Any], pointer: str, ref: str) -> Any:
        node: Any = doc
        if pointer in ("", "/"):
            return node
        for raw in pointer.lstrip("/").split("/"):
            part = unquote(raw).replace("~1", "/").replace("~0", "~")
            if isinstance(node, list):
                node = node[int(part)]
            elif isinstance(node, dict) and part in node:
                node = node[part]
            else:
                raise OpenApiError(f"{self.path}: unresolvable $ref {ref!r}")
        return node

    def _target(self, ref: str, base: Path) -> tuple[tuple[str, str], Any, Path]:
        if ref.startswith(("http://", "https://", "//")):
            raise OpenApiError(f"{self.path}: remote $ref {ref!r} is not supported; vendor the file")
        file_part, _, pointer = ref.partition("#")
        target_file = (base.parent / file_part).resolve() if file_part else base
        doc = self._load_file(target_file) if file_part else self._files[base]
        return (str(target_file), pointer), self._pointer(doc, pointer, ref), target_file

    def resolve(self, node: Any, base: Path | None = None, stack: tuple[tuple[str, str], ...] = ()) -> Any:
        """Return a deep copy of `node` with every `$ref` inlined; recursion is cut at depth 3."""
        base = base or self.path
        if isinstance(node, list):
            return [self.resolve(v, base, stack) for v in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node and isinstance(node["$ref"], str):
            key, target, target_file = self._target(node["$ref"], base)
            if stack.count(key) >= RECURSION_LIMIT:
                return copy.deepcopy(TRUNCATED_SCHEMA)
            resolved = self.resolve(target, target_file, (*stack, key))
            siblings = {k: v for k, v in node.items() if k != "$ref"}
            if siblings and isinstance(resolved, dict):  # 3.1 allows siblings next to $ref
                resolved = {**resolved, **self.resolve(siblings, base, stack)}
            return resolved
        return {k: self.resolve(v, base, stack) for k, v in node.items()}
