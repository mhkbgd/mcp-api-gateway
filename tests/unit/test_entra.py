"""Entra provider specifics (spec 5.4): v2 issuer, both audiences, tenant check, scopes, app tokens, overage."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from mcp_gateway.auth.providers.base import AuthError
from mcp_gateway.auth.providers.entra import EntraProvider
from mcp_gateway.auth.verifier import TokenVerifier
from mcp_gateway.config.models import EntraAuth
from tests.conftest import FakeIssuer

TENANT = "test-tenant"
CLIENT = "11111111-2222-3333-4444-555555555555"
ISS = f"https://login.test/{TENANT}/v2.0"


@pytest.fixture
def entra_issuer() -> FakeIssuer:
    return FakeIssuer(issuer=ISS)


async def verifier(entra_issuer: FakeIssuer, allow_app_tokens: bool = False) -> TokenVerifier:
    cfg = EntraAuth(
        tenant_id=TENANT, client_id=CLIENT, allow_app_tokens=allow_app_tokens, authority_host="https://login.test"
    )
    v = TokenVerifier(EntraProvider(cfg), httpx.AsyncClient(transport=httpx.MockTransport(entra_issuer.handler)))
    await v.initialize()
    return v


def mint(issuer: FakeIssuer, **kw: Any) -> str:
    extra = {"scp": "mcp.access", "tid": TENANT, **kw.pop("extra", {})}
    return issuer.mint(aud=kw.pop("aud", CLIENT), scope=None, extra=extra, **kw)


async def test_metadata_values(entra_issuer: FakeIssuer) -> None:
    v = await verifier(entra_issuer)
    assert v.provider.issuer == ISS
    assert v.provider.scopes_supported() == [f"api://{CLIENT}/mcp.access"]
    assert v.provider.jwks_uri == f"https://login.test/{TENANT}/discovery/v2.0/keys"


@pytest.mark.parametrize("aud", [CLIENT, f"api://{CLIENT}"])
async def test_both_audience_forms_accepted(entra_issuer: FakeIssuer, aud: str) -> None:
    v = await verifier(entra_issuer)
    p = await v.verify_access_token(mint(entra_issuer, aud=aud, roles=["Pets.Reader"]))
    assert p.roles == ("Pets.Reader",) and p.tenant_id == TENANT and p.user_id


async def test_graph_token_rejected(entra_issuer: FakeIssuer) -> None:
    v = await verifier(entra_issuer)
    with pytest.raises(AuthError, match="audience"):
        await v.verify_access_token(mint(entra_issuer, aud="https://graph.microsoft.com"))


async def test_wrong_tenant_rejected(entra_issuer: FakeIssuer) -> None:
    v = await verifier(entra_issuer)
    with pytest.raises(AuthError, match="different tenant"):
        await v.verify_access_token(mint(entra_issuer, extra={"tid": "other"}))


async def test_missing_scope_is_403(entra_issuer: FakeIssuer) -> None:
    v = await verifier(entra_issuer)
    with pytest.raises(AuthError) as e:
        await v.verify_access_token(mint(entra_issuer, extra={"scp": "User.Read"}))
    assert e.value.status == 403 and e.value.error == "insufficient_scope"


async def test_app_tokens_rejected_by_default_and_allowed_by_flag(entra_issuer: FakeIssuer) -> None:
    token = entra_issuer.mint(aud=CLIENT, scope=None, roles=["Weather.Reader"], extra={"tid": TENANT, "idtyp": "app"})
    with pytest.raises(AuthError, match="app-only"):
        await (await verifier(entra_issuer)).verify_access_token(token)
    p = await (await verifier(entra_issuer, allow_app_tokens=True)).verify_access_token(token)
    assert p.is_app and p.roles == ("Weather.Reader",)


async def test_group_overage_treated_as_empty(entra_issuer: FakeIssuer) -> None:
    v = await verifier(entra_issuer)
    p = await v.verify_access_token(mint(entra_issuer, groups=["g1"], extra={"_claim_names": {"groups": "src1"}}))
    assert p.groups == ()
