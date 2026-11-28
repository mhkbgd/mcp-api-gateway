"""Local development secret provider: secret://petstore-api-key -> $SECRET_PETSTORE_API_KEY."""

from __future__ import annotations

import os

from mcp_gateway.secrets.base import SecretError, SecretProvider


def env_var_name(name: str) -> str:
    return "SECRET_" + name.upper().replace("-", "_")


class EnvSecretProvider(SecretProvider):
    async def _fetch(self, name: str) -> str:
        var = env_var_name(name)
        value = os.environ.get(var)
        if value is None:
            raise SecretError(f"secret {name!r} not found (set environment variable {var})")
        return value
