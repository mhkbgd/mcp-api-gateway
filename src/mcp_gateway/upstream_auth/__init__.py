"""Factory for upstream auth implementations."""

from __future__ import annotations

import httpx

from mcp_gateway.config.models import (
    ApiKeyAuth,
    AzureManagedIdentityAuth,
    BasicAuth,
    BearerAuth,
    NoneAuth,
    OAuth2ClientCredentialsAuth,
    UpstreamAuthConfig,
)
from mcp_gateway.secrets.base import SecretProvider
from mcp_gateway.upstream_auth.api_key import ApiKeyUpstreamAuth
from mcp_gateway.upstream_auth.azure_managed_identity import AzureManagedIdentityUpstreamAuth
from mcp_gateway.upstream_auth.base import OutgoingAuth, UpstreamAuth
from mcp_gateway.upstream_auth.basic import BasicUpstreamAuth
from mcp_gateway.upstream_auth.bearer import BearerUpstreamAuth
from mcp_gateway.upstream_auth.none import NoAuth
from mcp_gateway.upstream_auth.oauth2_client_credentials import OAuth2ClientCredentialsAuthImpl

__all__ = ["OutgoingAuth", "UpstreamAuth", "build_upstream_auth"]


def build_upstream_auth(
    cfg: UpstreamAuthConfig, secrets: SecretProvider, transport: httpx.AsyncBaseTransport | None = None
) -> UpstreamAuth:
    match cfg:
        case NoneAuth():
            return NoAuth()
        case ApiKeyAuth():
            return ApiKeyUpstreamAuth(cfg, secrets)
        case BearerAuth():
            return BearerUpstreamAuth(cfg, secrets)
        case BasicAuth():
            return BasicUpstreamAuth(cfg, secrets)
        case OAuth2ClientCredentialsAuth():
            return OAuth2ClientCredentialsAuthImpl(cfg, secrets, transport)
        case AzureManagedIdentityAuth():
            return AzureManagedIdentityUpstreamAuth(cfg)
    raise ValueError(f"unsupported upstream auth type: {cfg!r}")  # pragma: no cover
