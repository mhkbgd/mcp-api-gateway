# Entra ID setup

Terraform (`infra/modules/entra_app`) creates everything below. This page explains what gets created and the
manual steps around it.

## What Terraform creates

- **App registration** `"<name> (<env>)"`:
  - Application ID URI `api://<client-id>`, access token version **2** (issuer
    `https://login.microsoftonline.com/<tenant>/v2.0`, `aud` = client ID GUID; the gateway accepts both forms).
  - Delegated scope **`mcp.access`**.
  - App roles (allowed member types User + Application) from the `app_roles` variable, with **stable UUIDs**.
    Defaults: `Weather.Reader`, `Pets.Reader`, `Pets.Admin`, `Gateway.Admin`.
  - Web redirect URI `https://<gateway>/auth/callback` (landing page). The FQDN is computed from the Container Apps
    environment's default domain, or from `custom_domain`, so there is no dependency cycle.
  - Public-client redirect URIs from `mcp_client_redirect_uris`, and public client flows enabled (PKCE, no secret).
  - Optional claims `upn`, `email`. Group claims (`ApplicationGroup`) only if `emit_group_claims = true`.
- **Service principal** with `app_role_assignment_required = true`: users or groups without an assignment cannot
  get a token at all (defense in depth on top of the policy file).
- **Client secret** for the landing page (rotated every 90 days via `time_rotating`), written to Key Vault as
  `landing-client-secret`.
- Optional pre-authorized clients (`preauthorized_client_ids`) and demo role assignments (`role_assignments`).

## Permissions needed

- The GitHub Actions identity gets Microsoft Graph **`Application.ReadWrite.OwnedBy`** (granted in
  `infra/bootstrap`, which needs a Privileged Role Administrator or Global Administrator once). It owns the apps it
  creates and can't touch any others.

## Manual steps

1. **Assign users or groups to app roles**: Entra admin center → Enterprise applications → *gateway* → Users and
   groups → Add assignment. Assign **groups to roles** rather than relying on group claims.
2. Optional: an Entra ID Governance **access package** per role, linked from the landing page
   (`gateway.access_request_url`).
3. For the nightly e2e test, create a test app registration with a federated credential for this repo's `dev`
   environment, assign it an app role on the gateway, and set `E2E_CLIENT_ID`, `GATEWAY_CLIENT_ID` and
   `E2E_EXPECTED_TOOLS` as GitHub variables. The dev gateway runs with `allow_app_tokens = true`; prod does not.

## Token checks done by the gateway

Signature (JWKS, `RS256`/`ES256` only), `iss` = v2 issuer, `aud` ∈ {`api://<client-id>`, `<client-id>`},
`exp`/`nbf` with 60 s skew, `tid` = configured tenant, `oid` present, `scp` contains `mcp.access` (otherwise
`403 insufficient_scope`). App-only tokens (`idtyp=app` or no `scp`) are rejected unless `allow_app_tokens`.
