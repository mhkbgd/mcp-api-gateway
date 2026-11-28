"""Policy engine: compile policies.yaml against the tool registry, then evaluate per call.

Semantics (spec 6.4):
1. A named principal group matches if ANY of its roles / groups / users match. "*" = any authenticated caller.
2. A rule applies to a tool if a principal entry matches, `api` matches (exact or "*"), and the tool matches
   ANY of `tools` (glob on the final tool name) or `endpoints` (method + path glob on the path template).
   A rule with neither `tools` nor `endpoints` applies to every tool of the API.
3. Explicit deny wins over allow. No matching allow = deny (default deny).
5. Evaluation uses the operation's method + path template, never the concrete URL.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Literal

from mcp_gateway.auth.principal import Principal
from mcp_gateway.config.loader import ConfigError
from mcp_gateway.config.models import PolicyConfig, PolicyRule, PrincipalGroup
from mcp_gateway.policy.matchers import method_match, name_glob_match, path_glob_match
from mcp_gateway.tools.definition import ToolDefinition
from mcp_gateway.tools.registry import ToolRegistry

Effect = Literal["allow", "deny"]


@dataclass(frozen=True)
class Decision:
    effect: Effect
    matched_rule_ids: tuple[str, ...] = ()
    reason: str = ""
    found: bool = True

    @property
    def allowed(self) -> bool:
        return self.effect == "allow"


@dataclass
class CompiledRule:
    rule: PolicyRule
    groups: list[PrincipalGroup | None]  # None = "*"

    def principal_matches(self, p: Principal) -> bool:
        for g in self.groups:
            if g is None:
                return True
            if any(r in p.roles for r in g.roles) or any(gr in p.groups for gr in g.groups) or p.user_id in g.users:
                return True
        return False


def rule_matches_tool(rule: PolicyRule, tool: ToolDefinition) -> bool:
    if rule.api != "*" and rule.api != tool.api_id:
        return False
    if rule.tools is None and rule.endpoints is None:
        return True
    if rule.tools and any(name_glob_match(g, tool.name) for g in rule.tools):
        return True
    return bool(
        rule.endpoints
        and any(
            method_match(e.method, tool.method) and path_glob_match(e.path, tool.path_template) for e in rule.endpoints
        )
    )


@dataclass
class PolicyEngine:
    registry: ToolRegistry
    index: dict[str, list[CompiledRule]]
    warnings: list[str] = field(default_factory=list)
    cache_ttl_seconds: float = 300.0
    cache_size: int = 2048
    _cache: OrderedDict[str, tuple[float, list[str]]] = field(default_factory=OrderedDict)

    @classmethod
    def compile(cls, policy: PolicyConfig, registry: ToolRegistry) -> PolicyEngine:
        problems: list[str] = []
        warnings: list[str] = []
        compiled: list[CompiledRule] = []
        for rule in policy.rules:
            groups: list[PrincipalGroup | None] = []
            for name in rule.principals:
                if name == "*":
                    groups.append(None)
                elif name in policy.principals:
                    groups.append(policy.principals[name])
                else:
                    problems.append(f"policies: rule {rule.id!r}: unknown principal group {name!r}")
            if rule.api != "*" and rule.api not in registry.apis:
                problems.append(f"policies: rule {rule.id!r}: unknown api {rule.api!r}")
                continue
            scope = [t.definition for t in registry if rule.api in ("*", t.definition.api_id)]
            zero: list[str] = []
            for g in rule.tools or []:
                if not any(name_glob_match(g, t.name) for t in scope):
                    zero.append(f"tool glob {g!r}")
            for e in rule.endpoints or []:
                if not any(
                    method_match(e.method, t.method) and path_glob_match(e.path, t.path_template) for t in scope
                ):
                    zero.append(f"endpoint {e.method} {e.path}")
            for z in zero:
                msg = f"policies: rule {rule.id!r}: {z} matches zero tools"
                (problems if policy.strict else warnings).append(msg)
            compiled.append(CompiledRule(rule=rule, groups=groups))
        if problems:
            raise ConfigError(problems)

        index: dict[str, list[CompiledRule]] = {}
        for t in registry:
            index[t.definition.name] = [c for c in compiled if rule_matches_tool(c.rule, t.definition)]
        return cls(registry=registry, index=index, warnings=warnings)

    def evaluate(self, principal: Principal, tool_name: str) -> Decision:
        rules = self.index.get(tool_name)
        if rules is None:
            return Decision("deny", (), "unknown tool", found=False)
        allows: list[str] = []
        denies: list[str] = []
        for c in rules:
            if c.principal_matches(principal):
                (allows if c.rule.effect == "allow" else denies).append(c.rule.id)
        if denies:
            return Decision("deny", tuple(denies), "explicit deny rule matched")
        if allows:
            return Decision("allow", tuple(allows), "allow rule matched")
        return Decision("deny", (), "no allow rule matched (default deny)")

    explain = evaluate

    def allowed_tool_names(self, principal: Principal) -> list[str]:
        key = principal.cache_key()
        now = time.monotonic()
        hit = self._cache.get(key)
        if hit and hit[0] > now:
            self._cache.move_to_end(key)
            return hit[1]
        names = [n for n in self.index if self.evaluate(principal, n).allowed]
        self._cache[key] = (now + self.cache_ttl_seconds, names)
        if len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)
        return names
