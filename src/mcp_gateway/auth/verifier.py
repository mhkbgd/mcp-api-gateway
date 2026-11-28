"""JWT validation with a cached JWKS (generic OIDC)."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx
import jwt

from mcp_gateway.auth.principal import Principal
from mcp_gateway.auth.providers.base import AuthError, IdentityProvider
from mcp_gateway.auth.providers.entra import EntraProvider
from mcp_gateway.auth.providers.generic_oidc import GenericOidcProvider
from mcp_gateway.config.models import AuthConfig

log = logging.getLogger(__name__)

ALLOWED_ALGORITHMS = ("RS256", "ES256")
LEEWAY_SECONDS = 60
JWKS_TTL_SECONDS = 3600
JWKS_MIN_REFRESH_INTERVAL = 60


def build_provider(cfg: AuthConfig) -> IdentityProvider:
    if cfg.provider == "entra":
        assert cfg.entra is not None
        return EntraProvider(cfg.entra)
    assert cfg.generic_oidc is not None
    return GenericOidcProvider(cfg.generic_oidc)


class TokenVerifier:
    def __init__(self, provider: IdentityProvider, http: httpx.AsyncClient):
        self.provider = provider
        self.http = http
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at = 0.0
        self._lock = asyncio.Lock()
        self.ready = False

    async def initialize(self) -> None:
        await self.provider.initialize(self.http)
        await self._refresh(force=True)
        self.ready = True

    async def _refresh(self, *, force: bool = False) -> None:
        async with self._lock:
            now = time.monotonic()
            if not force and now - self._fetched_at < JWKS_MIN_REFRESH_INTERVAL:
                return
            resp = await self.http.get(self.provider.jwks_uri)
            resp.raise_for_status()
            keys: dict[str, jwt.PyJWK] = {}
            for jwk in resp.json().get("keys", []):
                if jwk.get("use", "sig") != "sig":
                    continue
                try:
                    keys[jwk.get("kid", "")] = jwt.PyJWK(jwk)
                except (jwt.PyJWKError, jwt.InvalidKeyError):
                    continue
            self._keys = keys
            self._fetched_at = now

    async def _key_for(self, kid: str | None) -> jwt.PyJWK:
        if time.monotonic() - self._fetched_at > JWKS_TTL_SECONDS:
            await self._refresh(force=True)
        if kid is None and len(self._keys) == 1:
            return next(iter(self._keys.values()))
        if kid is not None and kid not in self._keys:
            await self._refresh()  # unknown kid: refetch, rate limited to once a minute
        if kid is None or kid not in self._keys:
            raise AuthError("unknown signing key")
        return self._keys[kid]

    async def decode(self, token: str, *, audiences: list[str]) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as e:
            raise AuthError("malformed token") from e
        alg = header.get("alg")
        if alg not in ALLOWED_ALGORITHMS:
            raise AuthError(f"token algorithm {alg!r} is not allowed")
        key = await self._key_for(header.get("kid"))
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key=key.key,
                algorithms=[alg],
                audience=audiences,
                issuer=self.provider.issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "iss", "aud"]},
            )
        except jwt.ExpiredSignatureError as e:
            raise AuthError("token expired") from e
        except jwt.InvalidAudienceError as e:
            raise AuthError("token audience is not this gateway") from e
        except jwt.InvalidIssuerError as e:
            raise AuthError("token issuer is not trusted") from e
        except jwt.ImmatureSignatureError as e:
            raise AuthError("token not yet valid") from e
        except jwt.PyJWTError as e:
            raise AuthError("token validation failed") from e
        return claims

    async def verify_access_token(self, token: str) -> Principal:
        p = self.provider
        claims = await self.decode(token, audiences=p.audiences)
        p.check_claims(claims)
        if p.is_app_token(claims):
            if not p.allow_app_tokens:
                raise AuthError("application (app-only) tokens are not accepted")
        else:
            granted = set(p.token_scopes(claims))
            if any(s not in granted for s in p.required_scopes):
                raise AuthError("token lacks the required scope", status=403, error="insufficient_scope")
        principal = p.map_claims(claims)
        if not principal.user_id:
            raise AuthError("token has no user identifier claim")
        return principal

    async def verify_id_token(self, token: str, *, client_id: str, nonce: str) -> dict[str, Any]:
        claims = await self.decode(token, audiences=[client_id])
        if claims.get("nonce") != nonce:
            raise AuthError("id token nonce mismatch")
        self.provider.check_claims(claims)
        return claims
