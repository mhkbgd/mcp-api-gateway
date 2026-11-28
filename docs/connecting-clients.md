# Connecting MCP clients

Signed-in users get ready-to-paste values on the gateway's landing page (`https://<gateway>/`):
the MCP URL, client ID and scope.

How it works: the client calls `/mcp`, receives `401` with
`WWW-Authenticate: Bearer resource_metadata="https://<gateway>/.well-known/oauth-protected-resource/mcp"`,
reads the authorization server (Entra) and scope from that document, signs the user in, and sends the access
token as `Authorization: Bearer`. The token's audience must be the gateway (`api://<client-id>`).

Entra ID supports neither Dynamic Client Registration nor Client ID Metadata Documents (checked 2026-11-29), so
clients use a **pre-registered client ID**: the gateway's own app registration, which allows public-client flows
with PKCE. Its redirect URIs come from the Terraform variable `mcp_client_redirect_uris`.

> Client behaviour changes often. The redirect URIs and settings below are what this template registers by
> default. Check them against each client's current documentation (see [open-items.md](open-items.md)).

## Claude (claude.ai / Claude Desktop custom connectors)

1. **Settings → Connectors → Add custom connector**.
2. URL: `https://<gateway>/mcp`.
3. **Advanced settings**: OAuth Client ID = the gateway client ID (shown on the landing page). Leave the secret
   empty (public client + PKCE).
4. Connect, then sign in with your work account.

Registered redirect URI: `https://claude.ai/api/mcp/auth_callback`.

## Claude Code

```bash
claude mcp add --transport http mcp-gateway https://<gateway>/mcp
# then run /mcp inside Claude Code to authenticate
```

## VS Code (GitHub Copilot agent mode)

`.vscode/mcp.json`:

```json
{ "servers": { "mcp-gateway": { "type": "http", "url": "https://<gateway>/mcp" } } }
```

VS Code has built-in Microsoft authentication for Entra-protected MCP servers. If it asks for a client ID, use the
gateway client ID. Its loopback redirect (`http://127.0.0.1:33418`) is registered by default.

## MCP Inspector / generic clients

| Setting | Value |
|---|---|
| Transport | Streamable HTTP |
| URL | `https://<gateway>/mcp` |
| Authorization server | `https://login.microsoftonline.com/<tenant>/v2.0` |
| Scope | `api://<client-id>/mcp.access` |
| Client ID | gateway client ID |

## curl / scripts

```bash
TOKEN=$(az account get-access-token --resource api://<client-id> --query accessToken -o tsv)
curl -s https://<gateway>/mcp -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

The Azure CLI must be pre-authorized for the gateway's scope. Add its app ID (`04b07795-8ddb-461a-bbee-02f9e1bf7b46`,
verify) to `preauthorized_client_ids`, or the user has to consent first.

## Locally

See the README: `make run`, then `make token`, `make client` or `make inspector`. The local mock issuer *does*
support DCR, so Inspector's full OAuth flow works without a pre-registered client.
