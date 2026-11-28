"""ASGI middleware guarding the MCP endpoint: Origin check + bearer token authentication.

Only `Authorization: Bearer` is accepted. The landing-page session cookie is never looked at here, and tokens
in the query string are rejected.
"""

from __future__ import annotations

import json
import logging
import uuid
from urllib.parse import parse_qs, urlparse

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from mcp_gateway.auth.providers.base import AuthError
from mcp_gateway.auth.resource_metadata import www_authenticate
from mcp_gateway.auth.verifier import TokenVerifier
from mcp_gateway.config.models import GatewayConfig

log = logging.getLogger(__name__)

PRINCIPAL_KEY = "gateway.principal"
REQUEST_ID_KEY = "gateway.request_id"


CORS_ALLOW_HEADERS = b"authorization, content-type, accept, mcp-protocol-version, mcp-session-id, last-event-id"
CORS_EXPOSE_HEADERS = b"www-authenticate, mcp-session-id, mcp-protocol-version"


def _with_cors(send: Send, origin: str) -> Send:
    async def wrapped(message: Message) -> None:
        if message["type"] == "http.response.start":
            message["headers"] = [
                *message.get("headers", []),
                (b"access-control-allow-origin", origin.encode("latin-1")),
                (b"access-control-expose-headers", CORS_EXPOSE_HEADERS),
                (b"vary", b"Origin"),
            ]
        await send(message)

    return wrapped


def _origin_of(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


class McpAuthMiddleware:
    def __init__(self, app: ASGIApp, *, cfg: GatewayConfig, verifier: TokenVerifier):
        self.app = app
        self.cfg = cfg
        self.verifier = verifier
        self.allowed_origins = {o.rstrip("/") for o in cfg.gateway.allowed_origins}
        self.allowed_origins.add(_origin_of(cfg.gateway.public_base_url))

    async def _reply(self, send: Send, status: int, body: dict[str, str], www_auth: str | None = None) -> None:
        headers = [(b"content-type", b"application/json"), (b"cache-control", b"no-store")]
        if www_auth:
            headers.append((b"www-authenticate", www_auth.encode()))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": json.dumps(body).encode()})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        provider = self.verifier.provider

        origin = headers.get("origin")
        if origin is not None and origin.rstrip("/") not in self.allowed_origins:
            log.warning("rejected /mcp request from disallowed origin", extra={"data": {"origin": origin[:200]}})
            await self._reply(send, 403, {"error": "forbidden", "error_description": "origin not allowed"})
            return
        if origin is not None:
            send = _with_cors(send, origin)
            if scope["method"] == "OPTIONS":  # CORS preflight from an allowed browser origin
                await send(
                    {
                        "type": "http.response.start",
                        "status": 204,
                        "headers": [
                            (b"access-control-allow-methods", b"GET, POST, DELETE"),
                            (b"access-control-allow-headers", CORS_ALLOW_HEADERS),
                            (b"access-control-max-age", b"600"),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": b""})
                return

        qs = parse_qs(scope.get("query_string", b"").decode("latin-1"))
        if "access_token" in qs:
            await self._reply(
                send,
                400,
                {
                    "error": "invalid_request",
                    "error_description": "tokens are only accepted in the Authorization header",
                },
                www_authenticate(self.cfg, provider, error="invalid_request"),
            )
            return

        if not self.verifier.ready:
            await self._reply(send, 503, {"error": "temporarily_unavailable", "error_description": "starting up"})
            return

        authz = headers.get("authorization")
        if not authz:
            await self._reply(
                send,
                401,
                {"error": "unauthorized", "error_description": "bearer token required"},
                www_authenticate(self.cfg, provider),
            )
            return
        scheme, _, token = authz.partition(" ")
        token = token.strip()
        try:
            if scheme.lower() != "bearer" or not token:
                raise AuthError("expected 'Authorization: Bearer <token>'")
            principal = await self.verifier.verify_access_token(token)
        except AuthError as e:
            log.info("token rejected", extra={"data": {"reason": e.description, "status": e.status}})
            await self._reply(
                send,
                e.status,
                {"error": e.error, "error_description": e.description},
                www_authenticate(self.cfg, provider, error=e.error, description=e.description),
            )
            return

        scope[PRINCIPAL_KEY] = principal
        scope[REQUEST_ID_KEY] = uuid.uuid4().hex
        await self.app(scope, receive, send)
