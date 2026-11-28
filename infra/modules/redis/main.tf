# Azure Cache for Redis (Basic/Standard). Microsoft is moving customers to Azure Managed Redis;
# check SKU availability in your region (docs/open-items.md).
resource "azurerm_redis_cache" "this" {
  name                          = var.name
  location                      = var.location
  resource_group_name           = var.resource_group_name
  capacity                      = var.capacity
  family                        = "C"
  sku_name                      = var.sku_name
  non_ssl_port_enabled          = false
  minimum_tls_version           = "1.2"
  public_network_access_enabled = var.public_network_access_enabled
  tags                          = var.tags
}
