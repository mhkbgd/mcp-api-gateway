"""Policy engine semantics (spec 6.4, every MUST has a test)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from mcp_gateway.auth.principal import Principal
from mcp_gateway.config.loader import ConfigError, load_config
from mcp_gateway.config.models import PolicyConfig
from mcp_gateway.policy.engine import PolicyEngine
from mcp_gateway.tools.registry import ToolRegistry, build_registry
from tests.conftest import CONFIG_DIR


@pytest.fixture(scope="module")
def registry() -> ToolRegistry:
    reg, _ = build_registry(load_config(CONFIG_DIR, env="local"))
    return reg


def engine(
    registry: ToolRegistry, rules: list[dict[str, Any]], principals: dict[str, Any] | None = None, strict: bool = True
) -> PolicyEngine:
    cfg = PolicyConfig.model_validate(
        {"version": 1, "default": "deny", "strict": strict, "principals": principals or {}, "rules": rules}
    )
    return PolicyEngine.compile(cfg, registry)


def P(roles: tuple[str, ...] = (), groups: tuple[str, ...] = (), user: str = "u1") -> Principal:
    return Principal(user_id=user, roles=roles, groups=groups)


GROUPS = {"readers": {"roles": ["R"], "groups": ["g-1"], "users": ["special-user"]}}


def test_default_deny_with_no_rules(registry: ToolRegistry) -> None:
    e = engine(registry, [])
    d = e.evaluate(P(("Anything",)), "petstore__get_pet")
    assert d.effect == "deny" and "default deny" in d.reason


@pytest.mark.parametrize(
    "principal",
    [P(roles=("R",)), P(groups=("g-1",)), P(user="special-user")],
    ids=["role", "group", "user"],
)
def test_principal_group_matches_any_of_roles_groups_users(registry: ToolRegistry, principal: Principal) -> None:
    e = engine(registry, [{"id": "r", "principals": ["readers"], "effect": "allow", "api": "petstore"}], GROUPS)
    assert e.evaluate(principal, "petstore__get_pet").allowed
    assert not e.evaluate(P(roles=("Other",)), "petstore__get_pet").allowed


def test_star_principal_matches_everyone(registry: ToolRegistry) -> None:
    e = engine(registry, [{"id": "r", "principals": ["*"], "effect": "allow", "api": "open-meteo"}])
    assert e.evaluate(P(), "open_meteo__forecast").allowed


def test_rule_without_tools_or_endpoints_covers_whole_api(registry: ToolRegistry) -> None:
    e = engine(registry, [{"id": "r", "principals": ["*"], "effect": "allow", "api": "petstore"}])
    assert all(e.evaluate(P(), t.definition.name).allowed for t in registry.for_api("petstore"))
    assert not e.evaluate(P(), "open_meteo__forecast").allowed


def test_api_wildcard(registry: ToolRegistry) -> None:
    e = engine(
        registry,
        [
            {
                "id": "r",
                "principals": ["*"],
                "effect": "allow",
                "api": "*",
                "endpoints": [{"method": "GET", "path": "/**"}],
            }
        ],
    )
    assert e.evaluate(P(), "open_meteo__forecast").allowed
    assert e.evaluate(P(), "petstore__get_pet").allowed
    assert not e.evaluate(P(), "petstore__add_pet").allowed


def test_tools_glob_and_endpoints_are_ored(registry: ToolRegistry) -> None:
    e = engine(
        registry,
        [
            {
                "id": "r",
                "principals": ["*"],
                "effect": "allow",
                "api": "petstore",
                "tools": ["petstore__add_*"],
                "endpoints": [{"method": "GET", "path": "/store/inventory"}],
            }
        ],
    )
    assert e.evaluate(P(), "petstore__add_pet").allowed
    assert e.evaluate(P(), "petstore__get_inventory").allowed
    assert not e.evaluate(P(), "petstore__get_pet").allowed


def test_explicit_deny_wins(registry: ToolRegistry) -> None:
    e = engine(
        registry,
        [
            {"id": "allow-all", "principals": ["*"], "effect": "allow", "api": "*"},
            {
                "id": "deny-delete",
                "principals": ["*"],
                "effect": "deny",
                "api": "*",
                "endpoints": [{"method": "DELETE", "path": "/**"}],
            },
        ],
    )
    d = e.evaluate(P(), "petstore__delete_pet")
    assert d.effect == "deny" and d.matched_rule_ids == ("deny-delete",)
    assert e.evaluate(P(), "petstore__get_pet").matched_rule_ids == ("allow-all",)


def test_path_template_not_concrete_url(registry: ToolRegistry) -> None:
    # A rule for /pet/findByStatus must not match /pet/{petId}, whatever petId value a caller sends.
    e = engine(
        registry,
        [
            {
                "id": "r",
                "principals": ["*"],
                "effect": "allow",
                "api": "petstore",
                "endpoints": [{"method": "GET", "path": "/pet/findByStatus"}],
            }
        ],
    )
    assert e.evaluate(P(), "petstore__find_pets_by_status").allowed
    assert not e.evaluate(P(), "petstore__get_pet").allowed


def test_single_star_matches_one_segment(registry: ToolRegistry) -> None:
    e = engine(
        registry,
        [
            {
                "id": "r",
                "principals": ["*"],
                "effect": "allow",
                "api": "petstore",
                "endpoints": [{"method": "*", "path": "/pet/*"}],
            }
        ],
    )
    allowed = {n for n in registry.names() if e.evaluate(P(), n).allowed}
    assert allowed == {
        "petstore__find_pets_by_status",
        "petstore__find_pets_by_tags",
        "petstore__get_pet",
        "petstore__update_pet_with_form",
        "petstore__delete_pet",
    }


def test_unknown_tool_is_not_found(registry: ToolRegistry) -> None:
    d = engine(registry, []).evaluate(P(), "nope")
    assert not d.found and d.effect == "deny"


@pytest.mark.parametrize(
    ("rule", "message"),
    [
        (
            {"id": "r", "principals": ["ghosts"], "effect": "allow", "api": "petstore"},
            "unknown principal group 'ghosts'",
        ),
        ({"id": "r", "principals": ["*"], "effect": "allow", "api": "nope"}, "unknown api 'nope'"),
        (
            {"id": "r", "principals": ["*"], "effect": "allow", "api": "petstore", "tools": ["x__*"]},
            "matches zero tools",
        ),
        (
            {
                "id": "r",
                "principals": ["*"],
                "effect": "allow",
                "api": "petstore",
                "endpoints": [{"method": "GET", "path": "/user/**"}],
            },
            "matches zero tools",
        ),
    ],
)
def test_validation_errors(registry: ToolRegistry, rule: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        engine(registry, [rule])


def test_zero_match_is_warning_when_not_strict(registry: ToolRegistry) -> None:
    e = engine(
        registry,
        [{"id": "r", "principals": ["*"], "effect": "allow", "api": "petstore", "tools": ["x__*"]}],
        strict=False,
    )
    assert e.warnings and "matches zero tools" in e.warnings[0]


def test_index_only_contains_applicable_rules(registry: ToolRegistry) -> None:
    e = engine(
        registry,
        [
            {"id": "pets", "principals": ["*"], "effect": "allow", "api": "petstore"},
            {"id": "meteo", "principals": ["*"], "effect": "allow", "api": "open-meteo"},
        ],
    )
    assert [c.rule.id for c in e.index["open_meteo__forecast"]] == ["meteo"]


def test_tool_list_cache_keyed_by_roles(registry: ToolRegistry) -> None:
    e = engine(registry, [{"id": "r", "principals": ["readers"], "effect": "allow", "api": "petstore"}], GROUPS)
    assert e.allowed_tool_names(P(roles=("R",))) != []
    assert e.allowed_tool_names(P(roles=())) == []  # same oid, new roles -> evaluated fresh
    assert len(e._cache) == 2


def test_repo_policies_compile() -> None:
    cfg = load_config(CONFIG_DIR, env="local")
    reg, _ = build_registry(cfg)
    PolicyEngine.compile(cfg.policies, reg)


def test_explain_cli_output(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from typer.testing import CliRunner

    from mcp_gateway.config.cli import app

    result = CliRunner().invoke(app, ["explain", "--roles", "Pets.Reader", "--config-dir", str(CONFIG_DIR)])
    assert result.exit_code == 0
    lines = {line.split()[1]: line.split()[0] for line in result.stdout.splitlines()}
    assert lines["petstore__get_pet"] == "ALLOW"
    assert lines["petstore__add_pet"] == "DENY"
    assert lines["open_meteo__forecast"] == "DENY"
