"""Local mock OpenID Connect / OAuth 2.1 issuer for development. NEVER deploy this.

Endpoints
  GET  /.well-known/openid-configuration      OIDC discovery
  GET  /.well-known/oauth-authorization-server RFC 8414 metadata (same document)
  GET  /jwks                                   signing keys
  GET  /authorize                              login form: pick a demo user or type roles
  POST /authorize                              issues an authorization code (PKCE S256 supported)
  POST /token                                  authorization_code | client_credentials | refresh_token
  POST /register                               dynamic client registration (accepts anything)
  POST /dev/mint                               mint an access token directly (used by `make token`)

Browser-facing URLs (authorization_endpoint) use $ISSUER; server-facing URLs (token, jwks) use the host the
caller used, so the same issuer works from the host (localhost:8080) and inside docker-compose (oidc:8080).

Run: uv run python devtools/mock_issuer.py   (env: ISSUER, AUDIENCE, PORT, KEY_FILE)
"""

from __future__ import annotations

import base64
import hashlib
import html
import os
import secrets
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import jwt
import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.routing import Route

ISSUER = os.environ.get("ISSUER", "http://localhost:8080").rstrip("/")
AUDIENCE = os.environ.get("AUDIENCE", "mcp-gateway")
TENANT = os.environ.get("TENANT_ID", "local-tenant")
TOKEN_TTL = int(os.environ.get("TOKEN_TTL", "3600"))
KEY_FILE = os.environ.get("KEY_FILE", "")
SCOPE = "mcp.access"

DEMO_USERS: dict[str, list[str]] = {
    "alice": ["Weather.Reader"],
    "bob": ["Pets.Reader"],
    "carol": ["Pets.Admin"],
    "dave": [],
    "admin": ["Gateway.Admin", "Weather.Reader"],
}


def _load_key() -> rsa.RSAPrivateKey:
    if KEY_FILE and Path(KEY_FILE).exists():
        key = serialization.load_pem_private_key(Path(KEY_FILE).read_bytes(), password=None)
        assert isinstance(key, rsa.RSAPrivateKey)
        return key
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    if KEY_FILE:
        Path(KEY_FILE).parent.mkdir(parents=True, exist_ok=True)
        Path(KEY_FILE).write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
    return key


KEY = _load_key()
_pub_der = KEY.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
KID = hashlib.sha256(_pub_der).hexdigest()[:16]
PUBLIC_JWK = {
    **jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True),
    "kid": KID,
    "use": "sig",
    "alg": "RS256",
}

CODES: dict[str, dict[str, Any]] = {}
REFRESH: dict[str, dict[str, Any]] = {}


def _sign(claims: dict[str, Any]) -> str:
    return jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": KID})


def _oid(username: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"mock-issuer:{username}"))


def user_claims(username: str, roles: list[str], groups: list[str]) -> dict[str, Any]:
    return {
        "sub": username,
        "oid": _oid(username),
        "tid": TENANT,
        "name": username.capitalize(),
        "preferred_username": f"{username}@example.com",
        "email": f"{username}@example.com",
        "roles": roles,
        "groups": groups,
    }


def access_token(
    base: dict[str, Any], *, client_id: str, scope: str, audience: str = AUDIENCE, ttl: int = TOKEN_TTL
) -> str:
    now = int(time.time())
    return _sign(
        {
            **base,
            "iss": ISSUER,
            "aud": audience,
            "iat": now,
            "nbf": now,
            "exp": now + ttl,
            "scope": scope,
            "azp": client_id,
            "jti": uuid.uuid4().hex,
        }
    )


def _split(v: str | None) -> list[str]:
    return [x.strip() for x in (v or "").replace(" ", ",").split(",") if x.strip()]


def _base(request: Request) -> str:
    return str(request.base_url).rstrip("/")


# ------------------------------------------------------------------------------ routes


async def discovery(request: Request) -> Response:
    base = _base(request)
    return JSONResponse(
        {
            "issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/authorize",
            "token_endpoint": f"{base}/token",
            "jwks_uri": f"{base}/jwks",
            "registration_endpoint": f"{base}/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "client_credentials", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "scopes_supported": ["openid", "profile", "email", SCOPE],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
            "client_id_metadata_document_supported": False,
        }
    )


async def jwks(_: Request) -> Response:
    return JSONResponse({"keys": [PUBLIC_JWK]})


FORM = """<!doctype html><html><head><meta charset="utf-8"><title>Mock issuer sign-in</title>
<style>body{{font:16px system-ui;max-width:560px;margin:40px auto;padding:0 16px}}
label{{display:block;margin:12px 0 4px}}input{{width:100%;padding:8px;font:inherit}}
button{{margin:4px 4px 4px 0;padding:8px 14px;font:inherit;cursor:pointer}}
code{{background:#eee;padding:1px 4px}}</style>
</head><body><h1>Mock issuer</h1><p>Local development only. Client <code>{client}</code> wants to sign you in and
will receive the result at <code>{redirect}</code>.</p>
<p>Quick pick:</p><form method="post">{hidden}{buttons}</form>
<hr><form method="post">{hidden}<label>Username</label><input name="username" value="alice" required>
<label>Roles (comma separated)</label><input name="roles" value="Weather.Reader">
<label>Groups (comma separated)</label><input name="groups" value="">
<p><button type="submit">Sign in</button></p></form></body></html>"""

AUTH_PARAMS = (
    "client_id",
    "redirect_uri",
    "state",
    "nonce",
    "code_challenge",
    "code_challenge_method",
    "scope",
    "resource",
)


async def authorize(request: Request) -> Response:
    src = request.query_params if request.method == "GET" else await request.form()
    params = {k: str(src.get(k, "")) for k in AUTH_PARAMS}
    if not params["redirect_uri"] or not params["client_id"]:
        return HTMLResponse("missing client_id or redirect_uri", status_code=400)
    if request.method == "GET":
        hidden = "".join(f'<input type="hidden" name="{k}" value="{html.escape(v)}">' for k, v in params.items())
        buttons = "".join(
            f'<button name="quick" value="{u}">{u} <small>({", ".join(r) or "no roles"})</small></button>'
            for u, r in DEMO_USERS.items()
        )
        return HTMLResponse(
            FORM.format(
                client=html.escape(params["client_id"]),
                redirect=html.escape(params["redirect_uri"]),
                hidden=hidden,
                buttons=buttons,
            )
        )
    quick = str(src.get("quick", ""))
    if quick in DEMO_USERS:
        username, roles, groups = quick, DEMO_USERS[quick], []
    else:
        username, roles, groups = (
            str(src.get("username", "user")).strip() or "user",
            _split(str(src.get("roles", ""))),
            _split(str(src.get("groups", ""))),
        )
    code = secrets.token_urlsafe(24)
    CODES[code] = {**params, "claims": user_claims(username, roles, groups), "exp": time.time() + 300}
    sep = "&" if "?" in params["redirect_uri"] else "?"
    q = {"code": code, "iss": ISSUER}
    if params["state"]:
        q["state"] = params["state"]
    return RedirectResponse(params["redirect_uri"] + sep + urlencode(q), status_code=302)


def _token_response(claims: dict[str, Any], client_id: str, scope: str, nonce: str | None) -> dict[str, Any]:
    now = int(time.time())
    out: dict[str, Any] = {
        "access_token": access_token(claims, client_id=client_id, scope=scope or SCOPE),
        "token_type": "Bearer",
        "expires_in": TOKEN_TTL,
        "scope": scope or SCOPE,
    }
    id_claims = {**claims, "iss": ISSUER, "aud": client_id, "iat": now, "exp": now + TOKEN_TTL}
    if nonce:
        id_claims["nonce"] = nonce
    out["id_token"] = _sign(id_claims)
    rt = secrets.token_urlsafe(24)
    REFRESH[rt] = {"claims": claims, "client_id": client_id, "scope": scope}
    out["refresh_token"] = rt
    return out


def _err(error: str, desc: str, status: int = 400) -> Response:
    return JSONResponse({"error": error, "error_description": desc}, status_code=status)


async def token(request: Request) -> Response:
    form = await request.form()
    grant = form.get("grant_type")
    client_id = str(form.get("client_id", ""))
    if not client_id and request.headers.get("authorization", "").lower().startswith("basic "):
        client_id = base64.b64decode(request.headers["authorization"][6:]).decode().split(":", 1)[0]
    if grant == "authorization_code":
        entry = CODES.pop(str(form.get("code", "")), None)
        if not entry or entry["exp"] < time.time():
            return _err("invalid_grant", "unknown or expired code")
        if form.get("redirect_uri") and form.get("redirect_uri") != entry["redirect_uri"]:
            return _err("invalid_grant", "redirect_uri mismatch")
        if entry["code_challenge"]:
            verifier = str(form.get("code_verifier", ""))
            digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            if digest != entry["code_challenge"]:
                return _err("invalid_grant", "PKCE verification failed")
        scope = " ".join(dict.fromkeys([*_split(entry["scope"]), SCOPE]))
        return JSONResponse(
            _token_response(entry["claims"], entry["client_id"] or client_id, scope, entry["nonce"] or None)
        )
    if grant == "refresh_token":
        r = REFRESH.get(str(form.get("refresh_token", "")))
        if not r:
            return _err("invalid_grant", "unknown refresh token")
        return JSONResponse(_token_response(r["claims"], r["client_id"], r["scope"], None))
    if grant == "client_credentials":
        roles = _split(str(form.get("roles", "")))
        claims = {
            "sub": client_id or "app",
            "oid": _oid(f"app:{client_id}"),
            "tid": TENANT,
            "idtyp": "app",
            "roles": roles,
            "name": f"app {client_id}",
        }
        return JSONResponse(
            {
                "access_token": access_token(claims, client_id=client_id or "app", scope=SCOPE),
                "token_type": "Bearer",
                "expires_in": TOKEN_TTL,
            }
        )
    return _err("unsupported_grant_type", f"grant_type {grant!r} is not supported")


async def register(request: Request) -> Response:
    try:
        body = await request.json()
    except ValueError:
        body = {}
    client_id = "dcr-" + secrets.token_hex(8)
    return JSONResponse(
        {
            **body,
            "client_id": client_id,
            "client_id_issued_at": int(time.time()),
            "token_endpoint_auth_method": "none",
        },
        status_code=201,
    )


async def mint(request: Request) -> Response:
    data: dict[str, Any] = (
        await request.json() if "json" in request.headers.get("content-type", "") else dict(await request.form())
    )
    user = str(data.get("user") or "alice")
    roles = data["roles"] if isinstance(data.get("roles"), list) else _split(str(data.get("roles", "")))
    groups = data["groups"] if isinstance(data.get("groups"), list) else _split(str(data.get("groups", "")))
    tok = access_token(
        user_claims(user, roles, groups),
        client_id=str(data.get("client_id") or "dev-cli"),
        scope=str(data.get("scope") or SCOPE),
        audience=str(data.get("aud") or AUDIENCE),
        ttl=int(data.get("ttl") or TOKEN_TTL),
    )
    return JSONResponse({"access_token": tok, "token_type": "Bearer", "expires_in": int(data.get("ttl") or TOKEN_TTL)})


app = Starlette(
    routes=[
        Route("/.well-known/openid-configuration", discovery),
        Route("/.well-known/oauth-authorization-server", discovery),
        Route("/jwks", jwks),
        Route("/authorize", authorize, methods=["GET", "POST"]),
        Route("/token", token, methods=["POST"]),
        Route("/register", register, methods=["POST"]),
        Route("/dev/mint", mint, methods=["POST"]),
        Route("/healthz", lambda _: JSONResponse({"status": "ok"})),
    ],
    middleware=[Middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])],
)

if __name__ == "__main__":
    uvicorn.run(
        app,
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8080")),
        log_level="warning",
    )
