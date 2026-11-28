"""The authenticated caller."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Principal:
    user_id: str  # stable id: Entra `oid`, or the configured claim for generic OIDC
    sub: str = ""
    tenant_id: str | None = None
    name: str | None = None
    username: str | None = None  # UPN / preferred_username
    roles: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    scopes: tuple[str, ...] = ()
    client_app_id: str | None = None  # azp / appid
    is_app: bool = False
    extra: dict[str, Any] = field(default_factory=dict, compare=False, hash=False)

    @property
    def oid(self) -> str:
        return self.user_id

    def cache_key(self) -> str:
        """Hash of everything authorization depends on (used to cache the per-principal tool list)."""
        raw = "\x1f".join([self.user_id, ",".join(sorted(self.roles)), ",".join(sorted(self.groups))])
        return hashlib.sha256(raw.encode()).hexdigest()

    def audit_dict(self) -> dict[str, Any]:
        return {
            "oid": self.user_id,
            "upn": self.username,
            "tid": self.tenant_id,
            "roles": list(self.roles),
            "is_app": self.is_app,
        }

    def session_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "sub": self.sub,
            "tenant_id": self.tenant_id,
            "name": self.name,
            "username": self.username,
            "roles": list(self.roles),
            "groups": list(self.groups),
        }

    @classmethod
    def from_session(cls, d: dict[str, Any]) -> Principal:
        return cls(
            user_id=str(d["user_id"]),
            sub=str(d.get("sub", "")),
            tenant_id=d.get("tenant_id"),
            name=d.get("name"),
            username=d.get("username"),
            roles=tuple(d.get("roles", [])),
            groups=tuple(d.get("groups", [])),
        )
