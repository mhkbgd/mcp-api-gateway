"""Load, interpolate and validate the config tree.

Layout (relative to the config dir):
    gateway.yaml            global settings
    gateway.<env>.yaml      optional overlay, deep-merged over gateway.yaml (a `null` value deletes a key)
    policies.yaml           RBAC rules
    apis/<api_id>/api.yaml  one folder per upstream API, plus its vendored OpenAPI file
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

import yaml
from pydantic import BaseModel, ValidationError

from mcp_gateway.config.models import SECRET_PREFIX, ApiConfig, GatewayConfig, PolicyConfig

_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")
MISSING_PLACEHOLDER = "https://missing-env.invalid"

M = TypeVar("M", bound=BaseModel)


class ConfigError(Exception):
    """Raised with one or more human-readable problems. Startup fails fast on this."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("Invalid configuration:\n" + "\n".join(f"  - {p}" for p in problems))


@dataclass
class LoadedApi:
    config: ApiConfig
    directory: Path

    @property
    def spec_path(self) -> Path:
        return (self.directory / self.config.openapi.source).resolve()


@dataclass
class LoadedConfig:
    config_dir: Path
    gateway: GatewayConfig
    policies: PolicyConfig
    apis: list[LoadedApi]
    warnings: list[str] = field(default_factory=list)


def read_yaml(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    except FileNotFoundError as e:
        raise ConfigError([f"{path}: file not found"]) from e
    except yaml.YAMLError as e:
        raise ConfigError([f"{path}: invalid YAML: {e}"]) from e


def deep_merge(base: Any, overlay: Any) -> Any:
    if isinstance(base, dict) and isinstance(overlay, dict):
        out = dict(base)
        for k, v in overlay.items():
            if v is None:
                out.pop(k, None)
            elif k in out:
                out[k] = deep_merge(out[k], v)
            else:
                out[k] = v
        return out
    return overlay


def interpolate(value: Any, *, source: str, allow_missing: bool, problems: list[str]) -> Any:
    """Replace `${VAR}` / `${VAR:-default}` in strings. Never inside secret references."""
    if isinstance(value, dict):
        return {
            k: interpolate(v, source=source, allow_missing=allow_missing, problems=problems) for k, v in value.items()
        }
    if isinstance(value, list):
        return [interpolate(v, source=source, allow_missing=allow_missing, problems=problems) for v in value]
    if not isinstance(value, str) or "${" not in value:
        return value
    if value.startswith(SECRET_PREFIX):
        problems.append(f"{source}: environment interpolation is not allowed in secret references ({value!r})")
        return value

    def repl(m: re.Match[str]) -> str:
        name, default = m.group(1), m.group(2)
        env_value = os.environ.get(name)
        if env_value not in (None, ""):
            return env_value
        if default is not None:
            return default
        if allow_missing:
            return MISSING_PLACEHOLDER
        problems.append(f"{source}: environment variable {name} is not set (referenced as ${{{name}}})")
        return ""

    return _ENV_RE.sub(repl, value)


def _format_validation_error(source: str, err: ValidationError) -> list[str]:
    out = []
    for e in err.errors():
        loc = ".".join(str(p) for p in e["loc"]) or "(root)"
        msg = e["msg"]
        if e["type"] == "extra_forbidden":
            msg = "unknown key (check for typos)"
        out.append(f"{source}: {loc}: {msg}")
    return out


def validate_model[M: BaseModel](model: type[M], data: Any, source: str) -> M:
    try:
        return model.model_validate(data if data is not None else {})
    except ValidationError as e:
        raise ConfigError(_format_validation_error(source, e)) from e


def load_config(config_dir: Path, *, env: str = "local", allow_missing_env: bool = False) -> LoadedConfig:
    config_dir = config_dir.resolve()
    problems: list[str] = []

    gw_path = config_dir / "gateway.yaml"
    raw = read_yaml(gw_path)
    overlay_path = config_dir / f"gateway.{env}.yaml"
    if overlay_path.exists():
        raw = deep_merge(raw, read_yaml(overlay_path))
    raw = interpolate(raw, source=str(gw_path), allow_missing=allow_missing_env, problems=problems)
    if problems:
        raise ConfigError(problems)
    gateway = validate_model(GatewayConfig, raw, str(gw_path))

    pol_path = config_dir / gateway.policies_file
    policies = validate_model(PolicyConfig, read_yaml(pol_path), str(pol_path))

    apis: list[LoadedApi] = []
    apis_dir = config_dir / gateway.apis_dir
    if not apis_dir.is_dir():
        raise ConfigError([f"{apis_dir}: apis directory not found"])
    for d in sorted(p for p in apis_dir.iterdir() if p.is_dir()):
        api_path = d / "api.yaml"
        if not api_path.exists():
            problems.append(f"{d}: missing api.yaml")
            continue
        try:
            data = interpolate(
                read_yaml(api_path), source=str(api_path), allow_missing=allow_missing_env, problems=problems
            )
            api = validate_model(ApiConfig, data, str(api_path))
        except ConfigError as e:
            problems.extend(e.problems)
            continue
        if api.id != d.name:
            problems.append(f"{api_path}: id {api.id!r} must equal its folder name {d.name!r}")
            continue
        if not api.enabled:
            continue
        loaded = LoadedApi(config=api, directory=d)
        if api.openapi.source.startswith(("http://", "https://")):
            problems.append(
                f"{api_path}: openapi.source must be a vendored file; put the URL in openapi.url and run "
                "`mcp-gateway fetch-specs` (the runtime never fetches specs from the network)"
            )
        elif not loaded.spec_path.is_file():
            problems.append(f"{api_path}: OpenAPI file {api.openapi.source!r} not found")
        elif not loaded.spec_path.is_relative_to(d.resolve()):
            problems.append(f"{api_path}: openapi.source must stay inside the API folder")
        else:
            apis.append(loaded)
    if problems:
        raise ConfigError(problems)
    return LoadedConfig(config_dir=config_dir, gateway=gateway, policies=policies, apis=apis)
