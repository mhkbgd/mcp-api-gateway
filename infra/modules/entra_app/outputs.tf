output "client_id" { value = azuread_application.this.client_id }
output "object_id" { value = azuread_application.this.object_id }
output "service_principal_object_id" { value = azuread_service_principal.this.object_id }
output "application_id_uri" { value = azuread_application_identifier_uri.this.identifier_uri }
output "scope" { value = "${azuread_application_identifier_uri.this.identifier_uri}/mcp.access" }
output "landing_client_secret" {
  value     = azuread_application_password.landing.value
  sensitive = true
}
