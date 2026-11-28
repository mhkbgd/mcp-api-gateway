"""ASGI app factory: create_app(settings) -> FastAPI.

Startup loads and validates all config, builds the tool registry and compiles policies; any error aborts
startup (fail fast, so a bad revision never becomes ready). OIDC discovery + JWKS are fetched in the
background with retries; /readyz turns 200 once that succeeded.

Run:  uvicorn --factory mcp_gateway.main:create_app --port 8000
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

import httpx
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from mcp_gateway.audit.logger import AuditLogger, setup_logging
from mcp_gateway.auth.middleware import McpAuthMiddleware
from mcp_gateway.auth.verifier import TokenVerifier, build_provider
from mcp_gateway.auth.web_session import WebSessionManager
from mcp_gateway.config.loader import LoadedConfig, load_config
from mcp_gateway.mcp_server import ToolPipeline, build_mcp_server
from mcp_gateway.policy.engine import PolicyEngine
from mcp_gateway.ratelimit.base import RateLimiter
from mcp_gateway.ratelimit.memory import MemoryRateLimiter
from mcp_gateway.secrets.base import SecretProvider
from mcp_gateway.secrets.env import EnvSecretProvider
from mcp_gateway.settings import Settings
from mcp_gateway.tools.executor import Executor, Resolver
from mcp_gateway.tools.registry import ToolRegistry, build_registry
from mcp_gateway.web.routes import add_metadata_routes, router

log = logging.getLogger("mcp_gateway")


@dataclass
class AppOverrides:
    """Test seams. Production code never sets these."""

    oidc_transport: httpx.AsyncBaseTransport | None = None
    upstream_transport: httpx.AsyncBaseTransport | None = None
    resolver: Resolver | None = None
    audit_stream: TextIO | None = None
    secret_provider: SecretProvider | None = None
    rate_limiter: RateLimiter | None = None
    configure_logging: bool = True


@dataclass
class GatewayState:
    settings: Settings
    cfg: LoadedConfig
    registry: ToolRegistry
    policy: PolicyEngine
    verifier: TokenVerifier
    pipeline: ToolPipeline
    secrets: SecretProvider
    web: WebSessionManager | None
    oidc_http: httpx.AsyncClient
    background: list[asyncio.Task[None]] = field(default_factory=list)


def _secret_provider(cfg: LoadedConfig) -> SecretProvider:
    s = cfg.gateway.secrets
    if s.provider == "env":
        return EnvSecretProvider(s.cache_ttl_seconds)
    from mcp_gateway.secrets.keyvault import KeyVaultSecretProvider

    assert s.keyvault_uri
    return KeyVaultSecretProvider(s.keyvault_uri, s.cache_ttl_seconds)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, *, hsts: bool):
        self.app = app
        self.headers = [
            (b"x-content-type-options", b"nosniff"),
            (b"referrer-policy", b"no-referrer"),
            (b"x-frame-options", b"DENY"),
            (
                b"content-security-policy",
                b"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                b"base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
            ),
        ]
        if hsts:
            self.headers.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                message["headers"] = list(message.get("headers", [])) + [
                    (k, v) for k, v in self.headers if k not in existing
                ]
            await send(message)

        await self.app(scope, receive, send_wrapper)


async def _init_verifier(verifier: TokenVerifier) -> None:
    delay = 1.0
    while True:
        try:
            await verifier.initialize()
            log.info("identity provider ready", extra={"data": {"issuer": verifier.provider.issuer}})
            return
        except Exception as e:
            log.warning(
                "identity provider discovery/JWKS fetch failed; retrying",
                extra={"data": {"error": f"{type(e).__name__}: {e}", "retry_in_s": delay}},
            )
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)


def create_app(settings: Settings | None = None, overrides: AppOverrides | None = None) -> FastAPI:
    settings = settings or Settings()
    ov = overrides or AppOverrides()
    if ov.configure_logging:
        setup_logging(settings.log_level)

    cfg = load_config(Path(settings.config_dir), env=settings.env, allow_missing_env=settings.allow_missing_env)
    registry, warnings = build_registry(cfg)
    policy = PolicyEngine.compile(cfg.policies, registry)
    for w in [*warnings, *policy.warnings]:
        log.warning(w)

    gw = cfg.gateway
    secrets = ov.secret_provider or _secret_provider(cfg)
    oidc_http = httpx.AsyncClient(timeout=10, transport=ov.oidc_transport)
    verifier = TokenVerifier(build_provider(gw.auth), oidc_http)
    executor = Executor(
        gw, registry.apis, secrets, env=settings.env, transport=ov.upstream_transport, resolver=ov.resolver
    )
    pipeline = ToolPipeline(
        cfg=gw,
        registry=registry,
        policy=policy,
        limiter=ov.rate_limiter or MemoryRateLimiter(),
        executor=executor,
        audit=AuditLogger(
            log_arguments=gw.audit.log_arguments, redact_keys=gw.audit.redact_keys, stream=ov.audit_stream
        ),
    )
    web = None
    if gw.auth.web_login and gw.auth.web_login.enabled:
        web = WebSessionManager(gw, gw.auth.web_login, verifier, secrets, oidc_http)

    server = build_mcp_server(pipeline)
    session_manager = StreamableHTTPSessionManager(
        app=server,
        stateless=True,  # no sticky sessions: ACA can scale horizontally
        json_response=True,
        # Origin validation (DNS-rebinding protection) is done by McpAuthMiddleware against config.
        security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        max_request_body_size=gw.limits.max_request_body_bytes,
    )
    state = GatewayState(
        settings=settings,
        cfg=cfg,
        registry=registry,
        policy=policy,
        verifier=verifier,
        pipeline=pipeline,
        secrets=secrets,
        web=web,
        oidc_http=oidc_http,
    )

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if gw.rate_limits.backend == "redis" and ov.rate_limiter is None:
            from mcp_gateway.ratelimit.redis import RedisRateLimiter

            assert gw.rate_limits.redis_url
            pipeline.limiter = RedisRateLimiter(await secrets.get(gw.rate_limits.redis_url), gw.rate_limits.fail_mode)
        if gw.audit.otel.enabled:
            from mcp_gateway.audit.otel import setup_otel

            await setup_otel(gw.audit.otel, secrets)
        state.background.append(asyncio.create_task(_init_verifier(verifier)))
        log.info(
            "gateway started",
            extra={"data": {"apis": list(registry.apis), "tools": len(registry), "env": settings.env}},
        )
        async with session_manager.run():
            try:
                yield
            finally:
                for t in state.background:
                    t.cancel()
                await executor.close()
                await pipeline.limiter.close()
                await secrets.close()
                await oidc_http.aclose()

    app = FastAPI(title=gw.gateway.name, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.gw = state
    app.add_middleware(SecurityHeadersMiddleware, hsts=gw.gateway.public_base_url.startswith("https://"))
    app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "web" / "static")), name="static")
    add_metadata_routes(router, gw.gateway.mcp_path)
    app.include_router(router)
    mcp_app = McpAuthMiddleware(StreamableHTTPASGIApp(session_manager), cfg=gw, verifier=verifier)
    app.router.routes.append(Route(gw.gateway.mcp_path, endpoint=mcp_app, methods=["GET", "POST", "DELETE", "OPTIONS"]))
    return app
