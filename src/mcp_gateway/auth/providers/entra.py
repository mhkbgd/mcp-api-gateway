"""Microsoft Entra ID (v2 tokens)."""

from __future__ import annotations

import logging
from typing import Any

from mcp_gateway.auth.principal import Principal
from mcp_gateway.auth.providers.base import AuthError, IdentityProvider, as_str_list
from mcp_gateway.config.models import EntraAuth

log = logging.getLogger(__name__)


class EntraProvider(IdentityProvider):
    name = "entra"

    def __init__(self, cfg: EntraAuth):
        self.cfg = cfg
        authority = f"{cfg.authority_host.rstrip('/')}/{cfg.tenant_id}"
        self.issuer = f"{authority}/v2.0"
        self.audiences = list(cfg.audiences)
        self.jwks_uri = f"{authority}/discovery/v2.0/keys"
        self.required_scopes = list(cfg.required_scopes)
        self.allow_app_tokens = cfg.allow_app_tokens
        self.authorization_endpoint = f"{authority}/oauth2/v2.0/authorize"
        self.token_endpoint = f"{authority}/oauth2/v2.0/token"
        self.end_session_endpoint = f"{authority}/oauth2/v2.0/logout"

    def scopes_supported(self) -> list[str]:
        return [s if "://" in s else f"api://{self.cfg.client_id}/{s}" for s in self.required_scopes]

    def token_scopes(self, claims: dict[str, Any]) -> tuple[str, ...]:
        return as_str_list(claims.get("scp"))

    def is_app_token(self, claims: dict[str, Any]) -> bool:
        return claims.get("idtyp") == "app" or "scp" not in claims

    def check_claims(self, claims: dict[str, Any]) -> None:
        if claims.get("tid") != self.cfg.tenant_id:
            raise AuthError("token was issued for a different tenant")
        if not claims.get("oid"):
            raise AuthError("token has no oid claim")

    def map_claims(self, claims: dict[str, Any]) -> Principal:
        groups = as_str_list(claims.get("groups"))
        if "groups" in (claims.get("_claim_names") or {}) or claims.get("hasgroups"):
            # Group overage (>200 groups): v1 treats groups as empty. Assign groups to app roles instead.
            log.warning(
                "groups overage claim detected; groups treated as empty",
                extra={"data": {"oid": claims.get("oid")}},
            )
            groups = ()
        return Principal(
            user_id=str(claims.get("oid", "")),
            sub=str(claims.get("sub", "")),
            tenant_id=claims.get("tid"),
            name=claims.get("name"),
            username=claims.get("preferred_username") or claims.get("upn") or claims.get("email"),
            roles=as_str_list(claims.get("roles")) if isinstance(claims.get("roles"), list) else (),
            groups=groups,
            scopes=self.token_scopes(claims),
            client_app_id=claims.get("azp") or claims.get("appid"),
            is_app=self.is_app_token(claims),
        )
