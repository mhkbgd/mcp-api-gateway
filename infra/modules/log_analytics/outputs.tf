output "workspace_id" { value = azurerm_log_analytics_workspace.this.id }
output "customer_id" { value = azurerm_log_analytics_workspace.this.workspace_id }
output "name" { value = azurerm_log_analytics_workspace.this.name }
output "app_insights_connection_string" {
  description = "Write this to Key Vault; never expose it as a plain output."
  value       = var.enable_app_insights ? azurerm_application_insights.this[0].connection_string : null
  sensitive   = true
}
