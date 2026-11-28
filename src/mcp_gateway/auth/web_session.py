"""Landing page sign-in: OIDC authorization code flow with PKCE, encrypted session cookie.

The session cookie only authenticates the landing page and /api/me. It is never accepted on /mcp.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken

from mcp_gateway.auth.principal import Principal
from mcp_gateway.auth.providers.base import AuthError
from mcp_gateway.auth.verifier import TokenVerifier
from mcp_gateway.config.models import GatewayConfig, WebLogin
from mcp_gateway.secrets.base import SecretProvider

LOGIN_COOKIE_TTL = 600


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def pkce_pair() -> tuple[str, str]:
    verifier = _b64url(secrets.token_bytes(32))
    challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge


@dataclass
class Session:
    principal: Principal
    sid: str
    expires_at: int


class WebSessionManager:
    def __init__(
        self,
        cfg: GatewayConfig,
        login: WebLogin,
        verifier: TokenVerifier,
        secret_provider: SecretProvider,
        http: httpx.AsyncClient,
    ):
        self.cfg = cfg
        self.login = login
        self.verifier = verifier
        self.secrets = secret_provider
        self.http = http
        self.secure = cfg.gateway.public_base_url.startswith("https://")
        prefix = "__Host-" if self.secure else ""
        self.session_cookie = f"{prefix}mcpgw_session"
        self.login_cookie = f"{prefix}mcpgw_login"
        self._fernet: Fernet | None = None
        self._mac_key = b""

    @property
    def redirect_uri(self) -> str:
        return self.cfg.gateway.public_base_url + "/auth/callback"

    async def _keys(self) -> Fernet:
        if self._fernet is None:
            raw = (await self.secrets.get(self.login.session_secret)).encode()
            self._fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"enc:" + raw).digest()))
            self._mac_key = hashlib.sha256(b"mac:" + raw).digest()
        return self._fernet

    async def _seal(self, data: dict[str, Any]) -> str:
        return (await self._keys()).encrypt(json.dumps(data).encode()).decode()

    async def _open(self, token: str | None, ttl: int) -> dict[str, Any] | None:
        if not token:
            return None
        try:
            data = json.loads((await self._keys()).decrypt(token.encode(), ttl=ttl))
        except (InvalidToken, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def cookie_kwargs(self, max_age: int) -> dict[str, Any]:
        return {"max_age": max_age, "httponly": True, "secure": self.secure, "samesite": "lax", "path": "/"}

    # ------------------------------------------------------------------ login flow

    async def start_login(self) -> tuple[str, str]:
        """Return (authorization URL, sealed login-state cookie value)."""
        if not self.verifier.provider.authorization_endpoint:
            raise AuthError("identity provider has no authorization endpoint", status=503)
        state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        code_verifier, challenge = pkce_pair()
        params = {
            "client_id": self.login.client_id,
            "response_type": "code",
            "redirect_uri": self.redirect_uri,
            "response_mode": "query",
            "scope": " ".join(self.login.scopes),
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        cookie = await self._seal({"state": state, "nonce": nonce, "cv": code_verifier})
        return f"{self.verifier.provider.authorization_endpoint}?{urlencode(params)}", cookie

    async def finish_login(self, *, code: str, state: str, login_cookie: str | None) -> str:
        """Validate the callback, exchange the code and return the sealed session cookie value."""
        pending = await self._open(login_cookie, LOGIN_COOKIE_TTL)
        if not pending or not hmac.compare_digest(str(pending.get("state")), state):
            raise AuthError("invalid or expired login state", status=400, error="invalid_request")
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "client_id": self.login.client_id,
            "code_verifier": pending["cv"],
        }
        if self.login.client_secret:
            data["client_secret"] = await self.secrets.get(self.login.client_secret)
        token_endpoint = self.verifier.provider.token_endpoint
        if not token_endpoint:
            raise AuthError("identity provider has no token endpoint", status=503)
        resp = await self.http.post(token_endpoint, data=data)
        if resp.status_code != 200:
            raise AuthError(f"code exchange failed (HTTP {resp.status_code})", status=400, error="invalid_grant")
        id_token = resp.json().get("id_token")
        if not isinstance(id_token, str):
            raise AuthError("token response has no id_token", status=400, error="invalid_grant")
        claims = await self.verifier.verify_id_token(id_token, client_id=self.login.client_id, nonce=pending["nonce"])
        principal = self.verifier.provider.map_claims(claims)
        ttl = self.login.session_ttl_minutes * 60
        return await self._seal(
            {"p": principal.session_dict(), "sid": secrets.token_urlsafe(16), "exp": int(time.time()) + ttl}
        )

    async def read_session(self, cookie: str | None) -> Session | None:
        data = await self._open(cookie, self.login.session_ttl_minutes * 60)
        if not data or int(data.get("exp", 0)) < time.time():
            return None
        try:
            return Session(Principal.from_session(data["p"]), str(data["sid"]), int(data["exp"]))
        except (KeyError, TypeError, ValueError):
            return None

    async def csrf_token(self, session: Session) -> str:
        await self._keys()
        return hmac.new(self._mac_key, session.sid.encode(), hashlib.sha256).hexdigest()

    async def check_csrf(self, session: Session, token: str) -> bool:
        return hmac.compare_digest(await self.csrf_token(session), token)
