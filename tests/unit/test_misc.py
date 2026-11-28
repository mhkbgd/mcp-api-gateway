"""Naming, matchers, rate limiter math, redaction, response shaping, serialization, upstream auth."""

from __future__ import annotations

import asyncio
import base64
import json

import httpx
import pytest
from hypothesis import given
from hypothesis import strategies as st

from mcp_gateway.audit.logger import REDACTED, AuditLogger, redact, register_secret_value, scrub
from mcp_gateway.config.models import (
    ApiKeyAuth,
    BasicAuth,
    BearerAuth,
    OAuth2ClientCredentialsAuth,
    Rate,
)
from mcp_gateway.openapi.naming import TOOL_NAME_RE, operation_name, snake_case, tool_name
from mcp_gateway.policy.matchers import path_glob_match
from mcp_gateway.ratelimit.base import Bucket
from mcp_gateway.ratelimit.memory import MemoryRateLimiter
from mcp_gateway.secrets.env import EnvSecretProvider, env_var_name
from mcp_gateway.tools.definition import ParamSpec
from mcp_gateway.tools.executor import ExecResult, encode_path_value, serialize_query
from mcp_gateway.tools.response import shape_response
from mcp_gateway.upstream_auth import OutgoingAuth, build_upstream_auth

# ------------------------------------------------------------------------------------------ naming


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("getPetById", "get_pet_by_id"),
        ("HTTPServerList", "http_server_list"),
        ("list-things v2", "list_things_v2"),
        ("already_snake", "already_snake"),
    ],
)
def test_snake_case(raw: str, expected: str) -> None:
    assert snake_case(raw) == expected


def test_operation_name_fallbacks() -> None:
    assert operation_name(override=None, operation_id=None, method="GET", path="/pet/{petId}") == "get_pet_pet_id"
    assert operation_name(override="my-name", operation_id="x", method="GET", path="/") == "my_name"


@given(api=st.from_regex(r"[a-z0-9-]{2,32}", fullmatch=True), op=st.text(min_size=1, max_size=200))
def test_tool_name_always_valid(api: str, op: str) -> None:
    name = tool_name(api, snake_case(op) or "op")
    assert TOOL_NAME_RE.match(name)
    assert len(name) <= 64


# ------------------------------------------------------------------------------------------ matchers


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("/pet/**", "/pet", True),
        ("/pet/**", "/pet/{petId}/uploadImage", True),
        ("/pet/*", "/pet/{petId}", True),
        ("/pet/*", "/pet/{petId}/uploadImage", False),
        ("/**", "/", True),
        ("/v1/*cast", "/v1/forecast", True),
        ("/store/inventory", "/store/order", False),
        ("/**/inventory", "/a/b/inventory", True),
    ],
)
def test_path_glob(pattern: str, path: str, expected: bool) -> None:
    assert path_glob_match(pattern, path) is expected


@given(segments=st.lists(st.from_regex(r"[a-zA-Z0-9{}_]{1,8}", fullmatch=True), max_size=6))
def test_double_star_matches_everything(segments: list[str]) -> None:
    path = "/" + "/".join(segments)
    assert path_glob_match("/**", path)
    assert path_glob_match(path, path)


# ------------------------------------------------------------------------------------------ rate limits


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


async def test_token_bucket_refill() -> None:
    clock = Clock()
    rl = MemoryRateLimiter(clock=clock)
    b = [Bucket("k", Rate(requests=2, per_seconds=10))]
    assert (await rl.acquire(b)).allowed
    assert (await rl.acquire(b)).allowed
    denied = await rl.acquire(b)
    assert not denied.allowed and denied.retry_after_seconds == 5
    clock.t = 5
    assert (await rl.acquire(b)).allowed


async def test_all_buckets_checked_atomically() -> None:
    clock = Clock()
    rl = MemoryRateLimiter(clock=clock)
    big, small = Bucket("big", Rate(requests=10, per_seconds=60)), Bucket("small", Rate(requests=1, per_seconds=60))
    assert (await rl.acquire([big, small])).allowed
    res = await rl.acquire([big, small])
    assert not res.allowed and res.exhausted_key == "small"
    # the big bucket was not charged for the rejected call
    assert rl._state["big"][0] == pytest.approx(9.0)


# ------------------------------------------------------------------------------------------ redaction


def test_redact_nested_keys() -> None:
    out = redact({"user": "a", "Password": "p", "nested": [{"api_key": "k", "ok": 1}]}, ["password", "api_key"])
    assert out == {"user": "a", "Password": REDACTED, "nested": [{"api_key": REDACTED, "ok": 1}]}


def test_registered_secrets_are_scrubbed(capsys: pytest.CaptureFixture[str]) -> None:
    register_secret_value("s3cr3t-value-xyz")
    assert scrub("prefix s3cr3t-value-xyz suffix") == f"prefix {REDACTED} suffix"
    AuditLogger(log_arguments=False, redact_keys=[]).emit(
        {"event": "x", "note": "s3cr3t-value-xyz", "arguments": {"a": 1}}
    )
    line = json.loads(capsys.readouterr().out)
    assert line["note"] == REDACTED and line["arguments"] is None and line["log_type"] == "mcp_audit"


# ------------------------------------------------------------------------------------------ serialization


def P(style: str = "form", explode: bool = True) -> ParamSpec:
    return ParamSpec(prop="p", wire_name="p", location="query", required=False, style=style, explode=explode)


def test_query_styles() -> None:
    assert serialize_query(P(), ["a", "b"]) == [("p", "a"), ("p", "b")]
    assert serialize_query(P(explode=False), ["a", "b"]) == [("p", "a,b")]
    assert serialize_query(P("pipeDelimited", False), ["a", "b"]) == [("p", "a|b")]
    assert serialize_query(P("deepObject"), {"x": 1}) == [("p[x]", "1")]
    assert serialize_query(P(), {"x": 1}) == [("x", "1")]
    assert serialize_query(P(), True) == [("p", "true")]
    assert serialize_query(P(), None) == []


def test_path_encoding() -> None:
    assert encode_path_value("a b/c") == "a%20b%2Fc"
    assert encode_path_value(".") == "%2E"
    assert encode_path_value([1, 2]) == "1%2C2"
    with pytest.raises(ValueError, match="must not be empty"):
        encode_path_value("")


# ------------------------------------------------------------------------------------------ response shaping


def test_shape_json_204_text_binary_and_errors() -> None:
    r = shape_response(ExecResult("success", 200, "application/json", b'{"a":1}'), 1000)
    assert r.content[0].text == '{\n  "a": 1\n}' and r.structured_content == {"a": 1}
    r = shape_response(ExecResult("success", 200, "application/json", b"[1]"), 1000)
    assert r.structured_content is None
    assert shape_response(ExecResult("success", 204), 1000).content[0].text == "OK (204 No Content)"
    assert shape_response(ExecResult("success", 200, "text/plain", b"hi"), 1000).content[0].text == "hi"
    r = shape_response(ExecResult("success", 200, "image/png", b"\x89PNG", total_bytes=4), 1000)
    assert r.content[0].text.startswith("Binary response (image/png, 4 bytes)")
    r = shape_response(ExecResult("upstream_error", 404, "application/json", b'{"m":"x"}'), 1000)
    assert r.is_error and r.content[0].text.startswith("HTTP 404:")
    r = shape_response(ExecResult("timeout", error="slow"), 1000)
    assert r.is_error


# ------------------------------------------------------------------------------------------ upstream auth / secrets


def test_env_secret_name_mapping() -> None:
    assert env_var_name("petstore-api-key") == "SECRET_PETSTORE_API_KEY"


async def test_upstream_auth_types(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_K", "kv")
    secrets = EnvSecretProvider()
    out = OutgoingAuth()
    await build_upstream_auth(
        ApiKeyAuth.model_validate({"type": "api_key", "in": "header", "name": "X-Key", "value": "secret://k"}), secrets
    ).apply(out)
    assert out.headers == {"X-Key": "kv"}
    out = OutgoingAuth(query=[("key", "client-supplied")])
    await build_upstream_auth(
        ApiKeyAuth.model_validate({"type": "api_key", "in": "query", "name": "key", "value": "secret://k"}), secrets
    ).apply(out)
    assert out.query == [("key", "kv")] and out.sensitive_query == {"key"}
    out = OutgoingAuth()
    await build_upstream_auth(BearerAuth(type="bearer", token="secret://k"), secrets).apply(out)
    assert out.headers["Authorization"] == "Bearer kv"
    out = OutgoingAuth()
    await build_upstream_auth(BasicAuth(type="basic", username="u", password="secret://k"), secrets).apply(out)
    assert out.headers["Authorization"] == "Basic " + base64.b64encode(b"u:kv").decode()


async def test_missing_secret_raises() -> None:
    from mcp_gateway.secrets.base import SecretError

    with pytest.raises(SecretError, match="SECRET_NOT_THERE"):
        await EnvSecretProvider().get("secret://not-there")


async def test_oauth2_client_credentials_caches_and_single_flights(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_CS", "client-secret")
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        form = dict(httpx.QueryParams(request.content.decode()))
        assert form["grant_type"] == "client_credentials" and form["client_secret"] == "client-secret"
        assert form["scope"] == "a b"
        return httpx.Response(200, json={"access_token": f"tok-{calls}", "expires_in": 3600})

    cfg = OAuth2ClientCredentialsAuth(
        type="oauth2_client_credentials",
        token_url="https://idp.test/token",
        client_id="c",
        client_secret="secret://cs",
        scopes=["a", "b"],
    )
    auth = build_upstream_auth(cfg, EnvSecretProvider(), httpx.MockTransport(handler))
    outs = [OutgoingAuth() for _ in range(5)]
    await asyncio.gather(*(auth.apply(o) for o in outs))
    assert calls == 1
    assert {o.headers["Authorization"] for o in outs} == {"Bearer tok-1"}
    await auth.close()
