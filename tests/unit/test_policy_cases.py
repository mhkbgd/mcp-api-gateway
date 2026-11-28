"""Table-driven tests against the real config/policies.yaml. Part of the PR gate for every policy change.

Add cases to tests/policy_cases/*.yaml:
    - principal: { roles: [Pets.Reader], groups: [], user: some-oid }
      tool: petstore__get_pet
      expected: allow            # allow | deny
      rule_ids: [pets-read]      # optional: exact matched rules
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from mcp_gateway.auth.principal import Principal
from mcp_gateway.config.loader import load_config
from mcp_gateway.policy.engine import PolicyEngine
from mcp_gateway.tools.registry import build_registry
from tests.conftest import CONFIG_DIR

CASES_DIR = Path(__file__).resolve().parents[1] / "policy_cases"


def _cases() -> list[Any]:
    out = []
    for f in sorted(CASES_DIR.glob("*.yaml")):
        for i, case in enumerate(yaml.safe_load(f.read_text()) or []):
            out.append(pytest.param(case, id=f"{f.stem}[{i}]-{case['tool']}-{case['expected']}"))
    return out


@pytest.fixture(scope="module")
def policy() -> PolicyEngine:
    cfg = load_config(CONFIG_DIR, env="local")
    registry, _ = build_registry(cfg)
    return PolicyEngine.compile(cfg.policies, registry)


@pytest.mark.parametrize("case", _cases())
def test_policy_case(policy: PolicyEngine, case: dict[str, Any]) -> None:
    p = case.get("principal", {})
    principal = Principal(
        user_id=p.get("user", "test-user"), roles=tuple(p.get("roles", [])), groups=tuple(p.get("groups", []))
    )
    assert case["tool"] in policy.index, f"unknown tool {case['tool']!r} in policy case"
    d = policy.evaluate(principal, case["tool"])
    assert d.effect == case["expected"], f"{case['tool']}: expected {case['expected']}, got {d.effect} ({d.reason})"
    if "rule_ids" in case:
        assert list(d.matched_rule_ids) == case["rule_ids"]
