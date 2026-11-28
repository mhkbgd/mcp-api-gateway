# Remote state in Azure Storage with Entra auth. The storage account/container come from infra/bootstrap
# and are passed at init time:
#   terraform init -backend-config="storage_account_name=$TFSTATE_STORAGE_ACCOUNT" \
#                  -backend-config="container_name=$TFSTATE_CONTAINER" \
#                  -backend-config="resource_group_name=$TFSTATE_RESOURCE_GROUP"
terraform {
  backend "azurerm" {
    key              = "mcp-gateway/prod.tfstate"
    use_azuread_auth = true
  }
}
