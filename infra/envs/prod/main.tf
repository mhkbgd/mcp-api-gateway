data "azurerm_client_config" "current" {}
data "azuread_client_config" "current" {}

locals {
  name     = "${var.prefix}-${var.env}"
  compact  = replace(local.name, "-", "")
  app_name = "${local.name}-app"
  tags = {
    project    = "mcp-gateway"
    env        = var.env
    owner      = var.owner
    managed-by = "terraform"
  }
  # The landing page callback depends on the app FQDN; compute it from the environment's default domain
  # (or the custom domain) up front so there is no dependency cycle (spec 11.8).
  fqdn       = coalesce(var.custom_domain, "${local.app_name}.${module.cae.default_domain}")
  public_url = "https://${local.fqdn}"
}

module "rg" {
  source   = "../../modules/resource_group"
  name     = "${local.name}-rg"
  location = var.location
  tags     = local.tags
}

module "logs" {
  source              = "../../modules/log_analytics"
  name                = "${local.name}-law"
  location            = var.location
  resource_group_name = module.rg.name
  retention_days      = var.log_retention_days
  enable_app_insights = var.enable_app_insights
  tags                = local.tags
}

module "acr" {
  source              = "../../modules/container_registry"
  name                = "${local.compact}acr"
  location            = var.location
  resource_group_name = module.rg.name
  tags                = local.tags
}

module "identity" {
  source              = "../../modules/managed_identity"
  name                = "${local.name}-id"
  location            = var.location
  resource_group_name = module.rg.name
  tags                = local.tags
}

module "cae" {
  source                     = "../../modules/container_apps_env"
  name                       = "${local.name}-cae"
  location                   = var.location
  resource_group_name        = module.rg.name
  log_analytics_workspace_id = module.logs.workspace_id
  tags                       = local.tags
}

module "entra_app" {
  source                      = "../../modules/entra_app"
  display_name                = "${var.gateway_display_name} (${var.env})"
  owners                      = distinct(concat([data.azuread_client_config.current.object_id], var.app_owners))
  app_roles                   = var.app_roles
  web_redirect_uris           = ["${local.public_url}/auth/callback"]
  public_client_redirect_uris = var.mcp_client_redirect_uris
  preauthorized_client_ids    = var.preauthorized_client_ids
  role_assignments            = var.role_assignments
}

module "redis" {
  count               = var.enable_redis ? 1 : 0
  source              = "../../modules/redis"
  name                = "${local.name}-redis"
  location            = var.location
  resource_group_name = module.rg.name
  tags                = local.tags
}

module "kv" {
  source                   = "../../modules/key_vault"
  name                     = "${local.name}-kv"
  location                 = var.location
  resource_group_name      = module.rg.name
  tenant_id                = data.azurerm_client_config.current.tenant_id
  purge_protection_enabled = var.env == "prod"
  allowed_ip_ranges        = var.key_vault_allowed_ip_ranges
  managed_secrets = merge(
    { "landing-client-secret" = module.entra_app.landing_client_secret },
    var.enable_app_insights ? { "appinsights-connection-string" = module.logs.app_insights_connection_string } : {},
    var.enable_redis ? { "redis-connection-string" = module.redis[0].connection_string } : {},
  )
  tags       = local.tags
  depends_on = [azurerm_role_assignment.deployer_kv_secrets_officer]
}

# --- role assignments ----------------------------------------------------------------------------

# The deploying identity writes Terraform-owned secrets. Scoped to the RG because the vault doesn't exist yet.
resource "azurerm_role_assignment" "deployer_kv_secrets_officer" {
  scope                = module.rg.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "app_acr_pull" {
  scope                = module.acr.id
  role_definition_name = "AcrPull"
  principal_id         = module.identity.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "app_kv_secrets_user" {
  scope                = module.kv.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = module.identity.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "app_metrics_publisher" {
  count                = var.enable_app_insights ? 1 : 0
  scope                = module.rg.id
  role_definition_name = "Monitoring Metrics Publisher"
  principal_id         = module.identity.principal_id
  principal_type       = "ServicePrincipal"
}

# --- the app ---------------------------------------------------------------------------------------

module "app" {
  source                       = "../../modules/container_app"
  name                         = local.app_name
  resource_group_name          = module.rg.name
  container_app_environment_id = module.cae.id
  identity_id                  = module.identity.id
  registry_server              = module.acr.login_server
  min_replicas                 = var.min_replicas
  max_replicas                 = var.max_replicas
  allowed_ip_ranges            = var.ingress_allowed_ip_ranges
  custom_domain                = var.custom_domain
  env = {
    ENV                    = var.env
    PUBLIC_BASE_URL        = local.public_url
    ENTRA_TENANT_ID        = data.azurerm_client_config.current.tenant_id
    ENTRA_CLIENT_ID        = module.entra_app.client_id
    ENTRA_ALLOW_APP_TOKENS = tostring(var.allow_app_tokens)
    KEY_VAULT_URI          = module.kv.uri
    AZURE_CLIENT_ID        = module.identity.client_id # selects the user-assigned identity
    LOG_LEVEL              = "INFO"
  }
  tags       = local.tags
  depends_on = [azurerm_role_assignment.app_acr_pull, azurerm_role_assignment.app_kv_secrets_user]
}

# --- alerting: spike in denied tool calls ------------------------------------------------------------

resource "azurerm_monitor_action_group" "ops" {
  count               = var.alert_email == null ? 0 : 1
  name                = "${local.name}-ops"
  resource_group_name = module.rg.name
  short_name          = "mcpgwops"
  email_receiver {
    name          = "ops"
    email_address = var.alert_email
  }
  tags = local.tags
}

resource "azurerm_monitor_scheduled_query_rules_alert_v2" "denials" {
  name                 = "${local.name}-denied-tool-calls"
  resource_group_name  = module.rg.name
  location             = var.location
  scopes               = [module.logs.workspace_id]
  description          = "More than ${var.denial_alert_threshold} denied MCP tool calls in 15 minutes."
  severity             = 2
  evaluation_frequency = "PT5M"
  window_duration      = "PT15M"

  criteria {
    query                   = <<-KQL
      ContainerAppConsoleLogs_CL
      | where ContainerAppName_s == "${local.app_name}"
      | extend a = parse_json(Log_s)
      | where tostring(a.log_type) == "mcp_audit" and tostring(a.decision) == "deny"
    KQL
    time_aggregation_method = "Count"
    operator                = "GreaterThan"
    threshold               = var.denial_alert_threshold
    failing_periods {
      minimum_failing_periods_to_trigger_alert = 1
      number_of_evaluation_periods             = 1
    }
  }

  dynamic "action" {
    for_each = azurerm_monitor_action_group.ops
    content {
      action_groups = [action.value.id]
    }
  }

  tags = local.tags
}
