# One-time bootstrap, run locally by an admin (spec 11.2):
#   * Storage account + container for Terraform state (Entra auth only, versioning, soft delete)
#   * User-assigned identity for GitHub Actions with OIDC federated credentials (no client secrets)
#   * Role assignments for that identity, plus the Graph permission to manage the gateway app registration
#
#   cd infra/bootstrap && terraform init && terraform apply -var subscription_id=... -var github_repo=owner/repo
#
# Requires: Owner on the subscription, and Privileged Role Administrator (or Global Admin) in Entra to grant
# the Graph app permission Application.ReadWrite.OwnedBy.

terraform {
  required_version = ">= 1.9"
  required_providers {
    azurerm = { source = "hashicorp/azurerm", version = "~> 4.0" }
    azuread = { source = "hashicorp/azuread", version = "~> 3.0" }
    random  = { source = "hashicorp/random", version = "~> 3.6" }
  }
}

provider "azurerm" {
  subscription_id     = var.subscription_id
  storage_use_azuread = true
  features {}
}

provider "azuread" {}

variable "subscription_id" { type = string }
variable "github_repo" {
  type        = string
  description = "owner/repo of the GitHub repository that deploys the gateway."
}
variable "location" {
  type    = string
  default = "westeurope"
}
variable "prefix" {
  type    = string
  default = "mcpgw"
}
variable "environments" {
  type    = list(string)
  default = ["dev", "prod"]
}

data "azurerm_client_config" "current" {}
data "azurerm_subscription" "current" {}

locals {
  tags = { project = "mcp-gateway", env = "shared", managed-by = "terraform" }
}

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

resource "azurerm_resource_group" "state" {
  name     = "${var.prefix}-tfstate-rg"
  location = var.location
  tags     = local.tags
}

resource "azurerm_storage_account" "state" {
  name                            = "${var.prefix}tfstate${random_string.suffix.result}"
  resource_group_name             = azurerm_resource_group.state.name
  location                        = var.location
  account_tier                    = "Standard"
  account_replication_type        = "ZRS"
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = false # Entra auth only
  default_to_oauth_authentication = true
  tags                            = local.tags

  blob_properties {
    versioning_enabled = true
    delete_retention_policy {
      days = 30
    }
    container_delete_retention_policy {
      days = 30
    }
  }
}

resource "azurerm_storage_container" "state" {
  name                  = "tfstate"
  storage_account_id    = azurerm_storage_account.state.id
  container_access_type = "private"
}

# --- GitHub Actions identity (OIDC) ------------------------------------------------------------------

resource "azurerm_user_assigned_identity" "github" {
  name                = "${var.prefix}-github-actions"
  resource_group_name = azurerm_resource_group.state.name
  location            = var.location
  tags                = local.tags
}

resource "azurerm_federated_identity_credential" "env" {
  for_each            = toset(var.environments)
  name                = "github-env-${each.value}"
  resource_group_name = azurerm_resource_group.state.name
  parent_id           = azurerm_user_assigned_identity.github.id
  audience            = ["api://AzureADTokenExchange"]
  issuer              = "https://token.actions.githubusercontent.com"
  subject             = "repo:${var.github_repo}:environment:${each.value}"
}

resource "azurerm_federated_identity_credential" "pull_request" {
  name                = "github-pull-request"
  resource_group_name = azurerm_resource_group.state.name
  parent_id           = azurerm_user_assigned_identity.github.id
  audience            = ["api://AzureADTokenExchange"]
  issuer              = "https://token.actions.githubusercontent.com"
  subject             = "repo:${var.github_repo}:pull_request" # plan only
}

resource "azurerm_role_assignment" "contributor" {
  scope                = data.azurerm_subscription.current.id
  role_definition_name = "Contributor"
  principal_id         = azurerm_user_assigned_identity.github.principal_id
  principal_type       = "ServicePrincipal"
}

# User Access Administrator, constrained (ABAC) to granting only the roles the env composition needs.
locals {
  assignable_roles = {
    AcrPull                    = "7f951dda-4ed3-4680-a7ca-43fe172d538d"
    KeyVaultSecretsUser        = "4633458b-17de-408a-b874-0445c86b69e6"
    KeyVaultSecretsOfficer     = "b86a8fe4-44ce-4948-aee5-eccb2c155cd7"
    MonitoringMetricsPublisher = "3913510d-42f4-4e42-8a64-420c390055eb"
  }
  role_guids = join(", ", values(local.assignable_roles))
}

resource "azurerm_role_assignment" "uaa_constrained" {
  scope                = data.azurerm_subscription.current.id
  role_definition_name = "User Access Administrator"
  principal_id         = azurerm_user_assigned_identity.github.principal_id
  principal_type       = "ServicePrincipal"
  condition_version    = "2.0"
  condition            = <<-EOT
    (
     (
      !(ActionMatches{'Microsoft.Authorization/roleAssignments/write'})
     )
     OR
     (
      @Request[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${local.role_guids}}
     )
    )
    AND
    (
     (
      !(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'})
     )
     OR
     (
      @Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${local.role_guids}}
     )
    )
  EOT
}

resource "azurerm_role_assignment" "state_blob" {
  scope                = azurerm_storage_container.state.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.github.principal_id
  principal_type       = "ServicePrincipal"
}

# Graph application permission so the pipeline can manage the app registrations it owns.
data "azuread_application_published_app_ids" "well_known" {}

data "azuread_service_principal" "msgraph" {
  client_id = data.azuread_application_published_app_ids.well_known.result["MicrosoftGraph"]
}

resource "azuread_app_role_assignment" "graph_app_owned_by" {
  app_role_id         = data.azuread_service_principal.msgraph.app_role_ids["Application.ReadWrite.OwnedBy"]
  principal_object_id = azurerm_user_assigned_identity.github.principal_id
  resource_object_id  = data.azuread_service_principal.msgraph.object_id
}

# --- outputs: set these as GitHub environment variables (not secrets; none of them are sensitive) ---------

output "AZURE_CLIENT_ID" { value = azurerm_user_assigned_identity.github.client_id }
output "AZURE_TENANT_ID" { value = data.azurerm_client_config.current.tenant_id }
output "AZURE_SUBSCRIPTION_ID" { value = var.subscription_id }
output "TFSTATE_RESOURCE_GROUP" { value = azurerm_resource_group.state.name }
output "TFSTATE_STORAGE_ACCOUNT" { value = azurerm_storage_account.state.name }
output "TFSTATE_CONTAINER" { value = azurerm_storage_container.state.name }
