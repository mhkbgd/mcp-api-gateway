"""OAuth 2.0 Protected Resource Metadata (RFC 9728) and WWW-Authenticate helpers."""

from __future__ import annotations

from typing import Any

from mcp_gateway.auth.providers.base import IdentityProvider
from mcp_gateway.config.models import GatewayConfig


def resource_url(cfg: GatewayConfig) -> str:
    return cfg.gateway.public_base_url + cfg.gateway.mcp_path


def metadata_url(cfg: GatewayConfig) -> str:
    return f"{cfg.gateway.public_base_url}/.well-known/oauth-protected-resource{cfg.gateway.mcp_path}"


def protected_resource_metadata(cfg: GatewayConfig, provider: IdentityProvider) -> dict[str, Any]:
    return {
        "resource": resource_url(cfg),
        "authorization_servers": provider.authorization_servers(),
        "scopes_supported": provider.scopes_supported(),
        "bearer_methods_supported": ["header"],
        "resource_name": cfg.gateway.name,
        "resource_documentation": cfg.gateway.public_base_url + "/",
    }


def _quote(v: str) -> str:
    return v.replace("\\", "\\\\").replace('"', '\\"')


def www_authenticate(
    cfg: GatewayConfig,
    provider: IdentityProvider,
    *,
    error: str | None = None,
    description: str | None = None,
) -> str:
    parts = [f'resource_metadata="{metadata_url(cfg)}"']
    scopes = provider.scopes_supported()
    if scopes:
        parts.append(f'scope="{_quote(" ".join(scopes))}"')
    if error:
        parts.append(f'error="{error}"')
    if description:
        parts.append(f'error_description="{_quote(description)}"')
    return "Bearer " + ", ".join(parts)
