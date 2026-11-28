# Operations

## Health

- `GET /healthz`: liveness (process up).
- `GET /readyz`: 200 once config is loaded (always, since startup fails fast otherwise) **and** the identity
  provider's discovery and JWKS were fetched. The ACA startup and readiness probes use it, so a revision with bad
  config never becomes ready and ACA keeps serving the previous one.

## Logs

Everything is one JSON object per line on stdout:

- `"log_type": "mcp_audit"`: one record per tool call (decision, rules, outcome, latency, upstream status,
  bytes). Arguments are only logged if `audit.log_arguments: true`, and then with configured keys redacted.
- `"log_type": "app"`: application logs.

Never logged: tokens, cookies, `Authorization` headers, query-string API keys, or upstream URLs. Every secret
value the gateway resolves is also scrubbed from all output as a last line of defense.

ACA sends stdout to Log Analytics. Depending on the environment's logs configuration the table is
**`ContainerAppConsoleLogs_CL`** (classic, used by this template's Terraform; columns `Log_s`,
`ContainerAppName_s`) or **`ContainerAppConsoleLogs`** (resource-specific; columns `Log`, `ContainerAppName`).
Check which table has data in your workspace and adapt the column names in the queries below.

## KQL

```kusto
// Base: all audit records for the gateway
let audit = ContainerAppConsoleLogs_CL
| where ContainerAppName_s startswith "mcpgw-"
| extend a = parse_json(Log_s)
| where tostring(a.log_type) == "mcp_audit"
| extend ts = todatetime(a.ts), upn = tostring(a.user.upn), oid = tostring(a.user.oid), tool = tostring(a.tool),
         api = tostring(a.api), decision = tostring(a.decision), outcome = tostring(a.outcome),
         total_ms = toint(a.latency_ms.total), upstream_status = toint(a.http.upstream_status);
// Calls per user per day
audit | summarize calls = count() by upn, day = bin(ts, 1d) | order by day desc, calls desc
```

```kusto
// Denials in the last 24h (who tried what)
audit | where ts > ago(24h) and decision in ("deny", "not_found")
| project ts, upn, tool, decision, rules = a.matched_rules, ip = tostring(a.client.ip) | order by ts desc
```

```kusto
// Top tools (7 days)
audit | where ts > ago(7d) and decision == "allow" | summarize calls = count() by tool | top 20 by calls
```

```kusto
// Error rate per API
audit | where ts > ago(24h) and decision == "allow"
| summarize total = count(), errors = countif(outcome != "success") by api
| extend error_rate = round(100.0 * errors / total, 2)
```

```kusto
// p95 latency per tool
audit | where ts > ago(24h) and decision == "allow"
| summarize p50 = percentile(total_ms, 50), p95 = percentile(total_ms, 95), calls = count() by tool
```

```kusto
// Rate limiting
audit | where ts > ago(24h) and decision == "rate_limited" | summarize hits = count() by upn, tool
```

**Alert** (created by Terraform as `<prefix>-<env>-denied-tool-calls`): more than `denial_alert_threshold` denied
calls in 15 minutes. Set `alert_email` to receive notifications.

## Runbooks

**Rotate an upstream secret.** `az keyvault secret set --vault-name <kv> --name <name> --value <new>`. Replicas
pick it up within `secrets.cache_ttl_seconds` (default 5 minutes); no redeploy needed. Revoke the old value once
it has expired from the cache.

**Landing page client secret.** Terraform rotates it every 90 days (`time_rotating`) and writes the new value to
Key Vault.

**Roll back.** `az containerapp update -n <app> -g <rg> --image <acr>/mcp-gateway@<previous digest>`, or run the
`deploy` workflow manually with the previous digest.

**Startup failing.** Check the revision's console logs. Config errors are printed as a list of
`file: key.path: problem`, and the previous revision keeps serving.

**Identity provider unreachable.** `/readyz` stays 503 and `identity provider discovery/JWKS fetch failed`
warnings repeat with backoff. Check egress to `login.microsoftonline.com`.

**Redis outage** (if `rate_limits.backend: redis`). With `fail_mode: open` (default), calls continue without
rate limiting and a warning is logged. Set `fail_mode: closed` to reject instead.

## Scaling notes

- Stateless MCP (`stateless=True`, JSON responses): any replica can serve any request, no sticky sessions.
- The in-memory rate limiter is per replica (effective limit = limit × replicas). Use Redis for exact limits.
- `max_concurrency_per_api` caps concurrent upstream requests per replica, to protect upstreams.

## CI notes

- `checkov` runs with `soft_fail: true` until findings are triaged. Known accepted findings: public ACR/Key Vault
  network access (no private endpoints by default), and the Basic Redis SKU in dev.
