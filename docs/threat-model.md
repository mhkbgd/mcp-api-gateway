# Threat model (STRIDE)

**Assets:** upstream service credentials (Key Vault), upstream data, user identity and audit trail, gateway
availability.
**Trust boundaries:** internet → ACA ingress → gateway; gateway → Entra (token validation); gateway → Key Vault
(managed identity); gateway → upstream APIs.

The core risk is a **confused deputy**: the gateway holds powerful upstream credentials and acts for many users.
The policy engine is the barrier between them, so it is default-deny, explicit-deny-wins, CI-validated,
table-tested and CODEOWNERS-protected.

| STRIDE | Threat | Controls (code / config) |
|---|---|---|
| Spoofing | Token for another app replayed (e.g. a Graph token) | Audience validation (`auth/verifier.py`), issuer + tenant (`tid`) checks, `RS256`/`ES256` only (`none`/`HS*` rejected), 60 s skew |
| Spoofing | Token in URLs leaking via logs or referrers | Tokens only accepted in `Authorization`; `?access_token=` rejected with 400 |
| Spoofing | Landing session cookie used against `/mcp` | `/mcp` only reads bearer tokens; the cookie is encrypted, `HttpOnly`, `Secure`, `SameSite=Lax` |
| Spoofing | DNS rebinding from a browser | `Origin` validated against `gateway.allowed_origins` on `/mcp` |
| Tampering | Path traversal / URL manipulation via arguments | Base URL fixed per API; path params percent-encoded incl. `/`; dot segments encoded; final path must stay under the base path |
| Tampering | Header injection | CR/LF/NUL rejected in header values; only allow-listed client headers forwarded; `Authorization`, `Cookie`, `Host`, `X-Forwarded-*` never taken from arguments |
| Tampering | Tool description poisoning | Specs are vendored and reviewed; no runtime spec fetching; overrides reviewed in PRs |
| Repudiation | User denies having made a call | One audit record per call (`oid`, UPN, tool, decision, rules, outcome) in Log Analytics; append-only, retention per compliance, RBAC on the workspace |
| Information disclosure | Token passthrough to upstreams | Never forwarded; upstreams get service credentials (`upstream_auth/*`). User identity only reaches upstream via the future `entra_obo` type |
| Information disclosure | Secrets in logs, images, state | Key Vault + managed identity; secrets referenced as `secret://`; loader rejects literals; log scrubber for resolved secrets; redaction test in CI; gitleaks; Terraform never holds upstream secret values |
| Information disclosure | Tool existence probing | Forbidden and unknown tools return the same error |
| Information disclosure | SSRF to internal networks / metadata endpoints | Host allow-list checked after URL build and on every redirect; resolved IPs must be public unless `allow_private_network`; https only (http only for local dev) |
| Denial of service | Request floods, huge payloads | Per-user and per-tool token buckets; request body cap; upstream timeouts; response byte cap; output char cap; per-API concurrency cap; ACA max replicas + HTTP scale rule |
| Elevation of privilege | Calling a tool that wasn't listed | Policy re-evaluated on every `tools/call`; tested |
| Elevation of privilege | Policy mistakes | Default deny; explicit deny wins; zero-match globs fail validation; policy table tests; CODEOWNERS security review |
| Elevation of privilege | Compromised container | Non-root UID 10001, no pip at runtime, minimal base image, single-purpose identity (AcrPull + Key Vault Secrets User only) |

## Residual risks and guidance

- **Prompt injection via upstream data.** Upstream responses are untrusted content for the model. API owners
  should keep `readOnlyHint` / `destructiveHint` accurate (defaults come from the HTTP method) so clients can ask
  for confirmation, and use read-only upstream credentials where possible.
- **Service credential scope.** Anything the gateway's credential can do, a policy mistake can expose. Grant
  upstream credentials least privilege.
- **DNS rebinding against the IP check.** The resolved-IP check and the connection are separate DNS lookups.
  For high-risk internal APIs, prefer network-level egress controls (VNet + NSG / firewall).
- **Role change latency.** Revoked roles stay effective until the user's token expires (60 to 90 minutes).
- **In-memory rate limits** are per replica. Use Redis for strict limits.

## Optional hardening

VNet-integrated ACA environment (`infrastructure_subnet_id`, `internal_only`), private endpoints for Key Vault
and ACR (ACR Premium), ingress IP restrictions (`ingress_allowed_ip_ranges`), Azure Front Door + WAF in front,
cosign image signing.
