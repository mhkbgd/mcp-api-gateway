"""Azure Key Vault secret provider (managed identity via DefaultAzureCredential)."""

from __future__ import annotations

from typing import Any

from mcp_gateway.secrets.base import SecretError, SecretProvider


class KeyVaultSecretProvider(SecretProvider):
    def __init__(self, vault_uri: str, ttl_seconds: float = 300):
        super().__init__(ttl_seconds)
        from azure.identity.aio import DefaultAzureCredential
        from azure.keyvault.secrets.aio import SecretClient

        # AZURE_CLIENT_ID selects the user-assigned managed identity in Azure Container Apps.
        self._credential: Any = DefaultAzureCredential(exclude_interactive_browser_credential=True)
        self._client: Any = SecretClient(vault_url=vault_uri, credential=self._credential)

    async def _fetch(self, name: str) -> str:
        try:
            secret = await self._client.get_secret(name)
        except Exception as e:
            raise SecretError(f"cannot read secret {name!r} from Key Vault: {type(e).__name__}") from e
        if secret.value is None:
            raise SecretError(f"secret {name!r} has no value")
        return str(secret.value)

    async def close(self) -> None:
        await self._client.close()
        await self._credential.close()
