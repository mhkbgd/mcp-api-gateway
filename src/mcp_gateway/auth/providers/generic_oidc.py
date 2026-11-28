"""Any OIDC provider (Okta, Auth0, Keycloak, the local mock issuer, ...) via discovery."""

from __future__ import annotations

from typing import Any

import httpx

from mcp_gateway.auth.principal import Principal
from mcp_gateway.auth.providers.base import IdentityProvider, as_str_list, claim_path
from mcp_gateway.config.models import GenericOidcAuth


class GenericOidcProvider(IdentityProvider):
    name = "generic_oidc"

    def __init__(self, cfg: GenericOidcAuth):
        self.cfg = cfg
        self.issuer = cfg.issuer.rstrip("/")
        self.audiences = list(cfg.audiences)
        self.required_scopes = list(cfg.required_scopes)
        self.allow_app_tokens = cfg.allow_app_tokens
        self.jwks_uri = cfg.jwks_uri or ""

    async def initialize(self, http: httpx.AsyncClient) -> None:
        url = self.cfg.discovery_url or f"{self.issuer}/.well-known/openid-configuration"
        resp = await http.get(url)
        resp.raise_for_status()
        meta = resp.json()
        if str(meta.get("issuer", "")).rstrip("/") != self.issuer:
            raise RuntimeError(f"discovery issuer {meta.get('issuer')!r} does not match configured {self.issuer!r}")
        self.jwks_uri = self.cfg.jwks_uri or meta["jwks_uri"]
        self.authorization_endpoint = meta.get("authorization_endpoint")
        self.token_endpoint = meta.get("token_endpoint")
        self.end_session_endpoint = meta.get("end_session_endpoint")

    def token_scopes(self, claims: dict[str, Any]) -> tuple[str, ...]:
        return as_str_list(claims.get("scope") or claims.get("scp"))

    def is_app_token(self, claims: dict[str, Any]) -> bool:
        return claims.get("idtyp") == "app"

    def map_claims(self, claims: dict[str, Any]) -> Principal:
        c = self.cfg.claims
        return Principal(
            user_id=str(claim_path(claims, c.user_id) or claims.get("sub", "")),
            sub=str(claims.get("sub", "")),
            tenant_id=claim_path(claims, c.tenant) if c.tenant else None,
            name=claim_path(claims, c.name),
            username=claim_path(claims, c.username),
            roles=as_str_list(claim_path(claims, c.roles)),
            groups=as_str_list(claim_path(claims, c.groups)),
            scopes=self.token_scopes(claims),
            client_app_id=claims.get("azp") or claims.get("client_id"),
            is_app=self.is_app_token(claims),
        )
