"""IdentityProvider: issuer/audience/claims specifics for one OIDC provider."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import httpx

from mcp_gateway.auth.principal import Principal


class AuthError(Exception):
    """Authentication failure, rendered as 401/403 with a WWW-Authenticate header (RFC 6750)."""

    def __init__(self, description: str, *, status: int = 401, error: str = "invalid_token"):
        super().__init__(description)
        self.description = description
        self.status = status
        self.error = error


def claim_path(claims: dict[str, Any], path: str) -> Any:
    node: Any = claims
    for part in path.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def as_str_list(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(v for v in value.split(" ") if v)
    if isinstance(value, (list, tuple)):
        return tuple(str(v) for v in value)
    return ()


class IdentityProvider(ABC):
    name: str
    issuer: str
    audiences: list[str]
    jwks_uri: str
    required_scopes: list[str]
    allow_app_tokens: bool
    authorization_endpoint: str | None = None
    token_endpoint: str | None = None
    end_session_endpoint: str | None = None

    async def initialize(self, http: httpx.AsyncClient) -> None:  # noqa: B027 - discovery hook
        """Fetch discovery metadata if the provider needs it."""

    @abstractmethod
    def map_claims(self, claims: dict[str, Any]) -> Principal: ...

    @abstractmethod
    def token_scopes(self, claims: dict[str, Any]) -> tuple[str, ...]: ...

    @abstractmethod
    def is_app_token(self, claims: dict[str, Any]) -> bool: ...

    def check_claims(self, claims: dict[str, Any]) -> None:  # noqa: B027 - extra provider checks
        """Raise AuthError for provider-specific violations (e.g. wrong tenant)."""

    def authorization_servers(self) -> list[str]:
        return [self.issuer]

    def scopes_supported(self) -> list[str]:
        return list(self.required_scopes)
