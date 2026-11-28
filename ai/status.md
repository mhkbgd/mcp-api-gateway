# Status

Last updated: 2026-11-29. Phases refer to SPEC.md section 18.

Legend: **Done** = implemented and verified as described. **Partial** = some parts missing (listed).
**Not verified** = written, but never run against the real target.

## Summary

| Phase | Scope | State |
|---|---|---|
| 0 Scaffold | uv project, ruff/mypy/pytest, Dockerfile, Makefile, CI | Done (Docker image build not verified locally) |
| 1 Config + OpenAPI tool generation | models, loader, `$ref` resolver, generator, naming, CLI | Done |
| 2 MCP server + executor | low-level server, stateless Streamable HTTP, upstream auth, SSRF controls | Done |
| 3 Authentication | OIDC verifier, Entra provider, RFC 9728 metadata, 401/403, Origin check, mock issuer | Done |
| 4 Authorization, rate limits, audit | policy engine, explain, filtering + enforcement, memory/Redis limiter, audit + redaction | Done (Redis limiter not run against a real Redis) |
| 5 Azure infra + delivery | Terraform bootstrap/modules/envs, Key Vault provider, managed identity auth, workflows | Not verified (passes `terraform validate`; never applied; workflows never run) |
| 6 Landing page + onboarding | OIDC web login, session cookie, APIs view, Connect tabs, `/api/me`, docs | Done |
| 7 Hardening + extras | OAuth proxy, `entra_obo`, OTel, prod env, alerts, VNet, cosign, e2e | Partial (see below) |
| 8 Admin UI | read-only policy explorer, then policy editing via PRs | Partial: read-only explorer done; editing not started |

## Verification evidence

- **Automated tests:** 171 passing (`make test`): unit (config, generator, golden, policy semantics, policy table
  cases, Entra provider, naming/matchers with hypothesis, rate limiter, redaction, serialization, upstream auth)
  and integration (full ASGI app in-process with the MCP SDK client: every auth case in SPEC.md section 16,
  filtering, enforcement of unlisted tools, SSRF, timeouts, truncation, redirects, rate limits, secrets-not-in-logs,
  landing page, admin explorer). Coverage on `policy/`, `auth/`, `openapi/`, `tools/`: 92% (gate 85%).
- **Live local run** (`make run`):
  - the demo script (`make demo`) passed against the real Open-Meteo and Petstore APIs;
  - curl, `make client`, and a full MCP OAuth discovery flow (SDK OAuth client: 401 → resource metadata →
    AS metadata → DCR → PKCE → token → tools) all worked;
  - landing page sign-in, sign-out and `/api/me` worked.
- **UI:** reviewed with headless Chrome screenshots at 1280px and 375px, in light and dark mode
  (landing signed out/in, empty state, error page, policy explorer).
- **Terraform:** `terraform validate` passes for `infra/bootstrap`, `infra/envs/dev`, `infra/envs/prod` (TF 1.10).
- **Lint/types:** ruff and `mypy --strict` clean.

## Not verified (environment limits at the time)

- `docker build` and `docker compose up` (Docker daemon was not running). `docker compose config` passes.
- Any Azure deployment, the GitHub Actions workflows, real Entra tokens, Key Vault access, ACA log tables.
- Real MCP clients against a deployed gateway (Claude, VS Code). Their redirect URIs are unverified.

## Phase 7 detail

| Item | State |
|---|---|
| OTel to App Insights | Code path exists (`audit/otel.py`, optional `otel` extra); never run |
| Prod environment | Terraform env + tfvars exist; deploy workflow promotes by digest; never run |
| Denial alert rule | Terraform `azurerm_monitor_scheduled_query_rules_alert_v2`; never fired |
| e2e nightly | `tests/e2e` + `e2e.yml`; tests skip without `E2E_*` env |
| OAuth proxy mode (SPEC 5.6) | Not started |
| `entra_obo` upstream auth | Not started |
| VNet / private endpoints | Variables for VNet integration exist; private endpoints not implemented |
| cosign signing | Not implemented |
