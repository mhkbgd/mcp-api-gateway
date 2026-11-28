"""Landing page, login, health and metadata routes."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from mcp_gateway import __version__
from mcp_gateway.auth.principal import Principal
from mcp_gateway.auth.providers.base import AuthError
from mcp_gateway.auth.resource_metadata import protected_resource_metadata, resource_url
from mcp_gateway.auth.web_session import LOGIN_COOKIE_TTL, Session

if TYPE_CHECKING:
    from mcp_gateway.main import GatewayState

log = logging.getLogger(__name__)
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
router = APIRouter()


def _state(request: Request) -> GatewayState:
    return request.app.state.gw  # type: ignore[no-any-return]


@router.get("/healthz", include_in_schema=False)
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz", include_in_schema=False)
async def readyz(request: Request) -> Response:
    st = _state(request)
    ready = st.verifier.ready
    return JSONResponse(
        {"status": "ready" if ready else "starting", "tools": len(st.registry)},
        status_code=200 if ready else 503,
    )


PUBLIC_CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, OPTIONS",
    "Access-Control-Allow-Headers": "mcp-protocol-version, content-type",
}


async def _metadata(request: Request) -> Response:
    if request.method == "OPTIONS":
        return Response(status_code=204, headers=PUBLIC_CORS)
    st = _state(request)
    return JSONResponse(
        protected_resource_metadata(st.cfg.gateway, st.verifier.provider),
        headers={"Cache-Control": "public, max-age=3600", **PUBLIC_CORS},
    )


def add_metadata_routes(router_: APIRouter, mcp_path: str) -> None:
    for path in ("/.well-known/oauth-protected-resource", f"/.well-known/oauth-protected-resource{mcp_path}"):
        if not any(getattr(r, "path", None) == path for r in router_.routes):
            router_.add_api_route(path, _metadata, methods=["GET", "OPTIONS"], include_in_schema=False)


# ------------------------------------------------------------------------------ access view


def access_view(st: GatewayState, principal: Principal) -> list[dict[str, Any]]:
    """APIs and endpoints the principal may call, computed with the same policy engine used on /mcp."""
    apis = []
    allowed = set(st.policy.allowed_tool_names(principal))
    for api_id, api in st.registry.apis.items():
        tools = [t for t in st.registry.for_api(api_id) if t.definition.name in allowed]
        if not tools:
            continue
        apis.append(
            {
                "id": api_id,
                "display_name": api.display_name,
                "description": api.description,
                "tools": [
                    {
                        "name": t.definition.name,
                        "method": t.definition.method,
                        "path": t.definition.path_template,
                        "summary": t.definition.title or "",
                        "read_only": t.definition.read_only,
                        "rules": list(st.policy.evaluate(principal, t.definition.name).matched_rule_ids),
                    }
                    for t in tools
                ],
            }
        )
    return apis


def connection_info(st: GatewayState) -> dict[str, Any]:
    gw = st.cfg.gateway
    provider = st.verifier.provider
    mcp_url = resource_url(st.cfg.gateway)
    client_id = gw.auth.entra.client_id if gw.auth.entra else (gw.auth.web_login.client_id if gw.auth.web_login else "")
    scopes = provider.scopes_supported()
    server_key = gw.gateway.name.lower().replace(" ", "-")
    vscode = {"servers": {server_key: {"type": "http", "url": mcp_url}}}
    if gw.auth.provider == "entra":
        token_cmd = f"az account get-access-token --resource api://{client_id} --query accessToken -o tsv"
    else:
        token_cmd = "make token USER=alice ROLES=Weather.Reader"  # noqa: S105
    curl = (
        f"TOKEN=$({token_cmd})\n"
        f"curl -s {mcp_url} \\\n"
        '  -H "Authorization: Bearer $TOKEN" \\\n'
        '  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \\\n'
        '  -d \'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\''
    )
    return {
        "mcp_url": mcp_url,
        "client_id": client_id,
        "scopes": " ".join(scopes),
        "authorization_server": ", ".join(provider.authorization_servers()),
        "vscode_json": json.dumps(vscode, indent=2),
        "claude_code": f"claude mcp add --transport http {server_key} {mcp_url}",
        "curl": curl,
    }


async def _session(request: Request) -> Session | None:
    web = _state(request).web
    if web is None:
        return None
    return await web.read_session(request.cookies.get(web.session_cookie))


def _base_context(st: GatewayState, principal: Principal | None = None) -> dict[str, Any]:
    gw = st.cfg.gateway.gateway
    return {
        "gateway_name": gw.name,
        "version": __version__,
        "git_sha": st.settings.git_sha[:12],
        "docs_url": gw.docs_url,
        "login_enabled": st.web is not None,
        "login_label": "Sign in with Microsoft" if st.cfg.gateway.auth.provider == "entra" else "Sign in",
        "user": principal,
        "is_admin": principal is not None and is_admin(st, principal),
    }


def is_admin(st: GatewayState, principal: Principal) -> bool:
    return any(r in principal.roles for r in st.cfg.gateway.gateway.admin_roles)


def error_page(
    request: Request, st: GatewayState, status: int, title: str, message: str, principal: Principal | None = None
) -> Response:
    ctx = {**_base_context(st, principal), "status": status, "title": title, "message": message}
    return templates.TemplateResponse(request, "error.html", ctx, status_code=status)


def access_summary(apis: list[dict[str, Any]]) -> dict[str, int]:
    tools = [t for api in apis for t in api["tools"]]
    read_only = sum(1 for t in tools if t["read_only"])
    return {"apis": len(apis), "tools": len(tools), "read_only": read_only, "writes": len(tools) - read_only}


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def index(request: Request) -> Response:
    st = _state(request)
    session = await _session(request)
    if session is None:
        ctx = {**_base_context(st), "signed_out": "signed_out" in request.query_params}
        return templates.TemplateResponse(request, "signed_out.html", ctx)
    web = st.web
    assert web is not None
    apis = access_view(st, session.principal)
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            **_base_context(st, session.principal),
            "active": "home",
            "apis": apis,
            "summary": access_summary(apis),
            "connect": connection_info(st),
            "csrf": await web.csrf_token(session),
            "access_text": st.cfg.gateway.gateway.access_request_text,
            "access_url": st.cfg.gateway.gateway.access_request_url,
        },
        headers={"Cache-Control": "no-store"},
    )


@router.get("/auth/login", include_in_schema=False)
async def login(request: Request) -> Response:
    web = _state(request).web
    if web is None:
        return error_page(
            request, _state(request), 404, "Sign-in unavailable", "Web sign-in is not configured for this gateway."
        )
    try:
        url, cookie = await web.start_login()
    except AuthError as e:
        return JSONResponse({"error": e.error, "error_description": e.description}, status_code=e.status)
    resp = RedirectResponse(url, status_code=302)
    resp.set_cookie(web.login_cookie, cookie, **web.cookie_kwargs(LOGIN_COOKIE_TTL))
    return resp


@router.get("/auth/callback", include_in_schema=False)
async def callback(
    request: Request, code: str | None = None, state: str | None = None, error: str | None = None
) -> Response:
    web = _state(request).web
    if web is None:
        return JSONResponse({"error": "web login is disabled"}, status_code=404)
    if error or not code or not state:
        log.info("identity provider returned an error", extra={"data": {"error": (error or "missing code")[:100]}})
        return error_page(
            request,
            _state(request),
            400,
            "Sign-in failed",
            "The sign-in was cancelled or did not complete. Please try again.",
        )
    try:
        session_cookie = await web.finish_login(
            code=code, state=state, login_cookie=request.cookies.get(web.login_cookie)
        )
    except AuthError as e:
        log.info("landing page login failed", extra={"data": {"reason": e.description}})
        return error_page(
            request, _state(request), 400, "Sign-in failed", "Your sign-in could not be verified. Please try again."
        )
    resp = RedirectResponse("/", status_code=303)
    resp.delete_cookie(web.login_cookie, path="/", secure=web.secure, httponly=True, samesite="lax")
    resp.set_cookie(web.session_cookie, session_cookie, **web.cookie_kwargs(web.login.session_ttl_minutes * 60))
    return resp


@router.post("/auth/logout", include_in_schema=False)
async def logout(request: Request, csrf: str = Form("")) -> Response:
    web = _state(request).web
    session = await _session(request)
    if web is None or session is None:
        return RedirectResponse("/", status_code=303)
    if not await web.check_csrf(session, csrf):
        return JSONResponse({"error": "invalid csrf token"}, status_code=403)
    resp = RedirectResponse("/?signed_out=1", status_code=303)
    resp.delete_cookie(web.session_cookie, path="/", secure=web.secure, httponly=True, samesite="lax")
    return resp


@router.get("/api/me", include_in_schema=False)
async def me(request: Request) -> Response:
    st = _state(request)
    session = await _session(request)
    if session is None:
        return JSONResponse({"error": "not signed in"}, status_code=401)
    p = session.principal
    return JSONResponse(
        {
            "user": {
                "id": p.user_id,
                "name": p.name,
                "username": p.username,
                "roles": list(p.roles),
                "groups": list(p.groups),
            },
            "apis": access_view(st, p),
            "connect": connection_info(st),
        },
        headers={"Cache-Control": "no-store"},
    )


# ------------------------------------------------------------------------------ admin: policy explorer


def _split_param(value: str | None) -> tuple[str, ...]:
    return tuple(v.strip() for v in (value or "").replace("\n", ",").split(",") if v.strip())


def policy_overview(st: GatewayState) -> dict[str, Any]:
    """Rules, principal groups and per-rule tool counts, straight from the compiled policy."""
    pol = st.cfg.policies
    tools_per_rule: dict[str, int] = {r.id: 0 for r in pol.rules}
    for compiled in st.policy.index.values():
        for c in compiled:
            tools_per_rule[c.rule.id] += 1
    rules = []
    for r in pol.rules:
        if r.tools is None and r.endpoints is None:
            scope = ["all tools"]
        else:
            scope = [f"{e.method} {e.path}" for e in r.endpoints or []] + list(r.tools or [])
        rules.append(
            {
                "id": r.id,
                "description": r.description,
                "effect": r.effect,
                "principals": r.principals,
                "api": r.api,
                "scope": scope,
                "tool_count": tools_per_rule[r.id],
            }
        )
    groups = [{"name": n, "roles": g.roles, "groups": g.groups, "users": g.users} for n, g in pol.principals.items()]
    known_roles = sorted({role for g in pol.principals.values() for role in g.roles})
    return {"rules": rules, "groups": groups, "known_roles": known_roles}


def explain_all(st: GatewayState, principal: Principal) -> list[dict[str, Any]]:
    rows = []
    for t in st.registry:
        d = st.policy.evaluate(principal, t.definition.name)
        rows.append(
            {
                "name": t.definition.name,
                "api": t.definition.api_id,
                "method": t.definition.method,
                "path": t.definition.path_template,
                "effect": d.effect,
                "rules": list(d.matched_rule_ids),
                "reason": d.reason,
            }
        )
    rows.sort(key=lambda r: (r["effect"] != "allow", r["api"], r["name"]))
    return rows


@router.get("/admin", response_class=HTMLResponse, include_in_schema=False)
async def admin(
    request: Request,
    roles: str | None = None,
    groups: str | None = None,
    user: str | None = None,
    roles_pick: Annotated[list[str] | None, Query()] = None,
) -> Response:
    """Read-only policy explorer (spec Phase 8, step 1). Restricted to gateway.admin_roles."""
    st = _state(request)
    session = await _session(request)
    if session is None:
        return RedirectResponse("/auth/login", status_code=302)
    if not is_admin(st, session.principal):
        return error_page(
            request,
            st,
            403,
            "Admins only",
            "The policy explorer is available to gateway administrators.",
            session.principal,
        )
    web = st.web
    assert web is not None
    probe = None
    results: list[dict[str, Any]] = []
    picked = tuple(dict.fromkeys([*(roles_pick or []), *_split_param(roles)]))
    probe_groups = _split_param(groups)
    probe_user = (user or "").strip()
    query: dict[str, Any] = {"roles": picked, "groups": probe_groups, "user": probe_user}
    if roles is not None or groups is not None or user is not None or roles_pick:
        probe = Principal(user_id=probe_user or "explorer-probe", roles=picked, groups=probe_groups)
        results = explain_all(st, probe)
    allowed = sum(1 for r in results if r["effect"] == "allow")
    return templates.TemplateResponse(
        request,
        "admin.html",
        {
            **_base_context(st, session.principal),
            "active": "admin",
            "csrf": await web.csrf_token(session),
            "overview": policy_overview(st),
            "query": query,
            "probed": probe is not None,
            "results": results,
            "allowed_count": allowed,
            "tool_count": len(st.registry),
            "api_count": len(st.registry.apis),
        },
        headers={"Cache-Control": "no-store"},
    )
