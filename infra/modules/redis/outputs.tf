output "id" { value = azurerm_redis_cache.this.id }
output "connection_string" {
  description = "rediss:// URL for the gateway. Store in Key Vault only."
  value       = "rediss://:${azurerm_redis_cache.this.primary_access_key}@${azurerm_redis_cache.this.hostname}:${azurerm_redis_cache.this.ssl_port}/0"
  sensitive   = true
}
