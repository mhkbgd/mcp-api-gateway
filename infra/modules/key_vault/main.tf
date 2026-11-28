resource "azurerm_key_vault" "this" {
  name                          = var.name
  location                      = var.location
  resource_group_name           = var.resource_group_name
  tenant_id                     = var.tenant_id
  sku_name                      = "standard"
  rbac_authorization_enabled    = true
  soft_delete_retention_days    = var.soft_delete_retention_days
  purge_protection_enabled      = var.purge_protection_enabled
  public_network_access_enabled = var.public_network_access_enabled
  tags                          = var.tags

  network_acls {
    bypass         = "AzureServices"
    default_action = length(var.allowed_ip_ranges) > 0 ? "Deny" : "Allow"
    ip_rules       = var.allowed_ip_ranges
  }
}

# Terraform-owned secrets only. Upstream API secrets are set out of band:
#   az keyvault secret set --vault-name <kv> --name petstore-api-key --value <value>
resource "random_password" "session_signing_key" {
  length  = 64
  special = false
}

resource "azurerm_key_vault_secret" "session_signing_key" {
  name         = "session-signing-key"
  value        = random_password.session_signing_key.result
  key_vault_id = azurerm_key_vault.this.id
  content_type = "landing page session key"
  lifecycle {
    ignore_changes = [value] # operators may rotate it
  }
}

resource "azurerm_key_vault_secret" "managed" {
  for_each     = nonsensitive(toset(keys(var.managed_secrets)))
  name         = each.value
  value        = var.managed_secrets[each.value]
  key_vault_id = azurerm_key_vault.this.id
}
