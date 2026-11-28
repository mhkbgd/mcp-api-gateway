variable "subscription_id" { type = string }
variable "env" {
  type = string
  validation {
    condition     = contains(["dev", "prod"], var.env)
    error_message = "env must be dev or prod."
  }
}
variable "prefix" {
  type        = string
  default     = "mcpgw"
  description = "Short, lowercase alphanumeric prefix for resource names."
}
variable "location" {
  type    = string
  default = "westeurope"
}
variable "owner" {
  type    = string
  default = "platform-team"
}
variable "gateway_display_name" {
  type    = string
  default = "Contoso MCP Gateway"
}
variable "app_roles" {
  type = map(object({
    id          = string
    description = string
  }))
  default = {
    "Weather.Reader" = { id = "5d8e1a2b-0c3f-4b6a-9e1d-7f2a3b4c5d01", description = "Call Open-Meteo forecast tools" }
    "Pets.Reader"    = { id = "5d8e1a2b-0c3f-4b6a-9e1d-7f2a3b4c5d02", description = "Read Petstore data" }
    "Pets.Admin"     = { id = "5d8e1a2b-0c3f-4b6a-9e1d-7f2a3b4c5d03", description = "Manage Petstore data (no deletes)" }
    "Gateway.Admin"  = { id = "5d8e1a2b-0c3f-4b6a-9e1d-7f2a3b4c5d04", description = "Administer the MCP gateway" }
  }
}
variable "mcp_client_redirect_uris" {
  type        = list(string)
  default     = ["https://claude.ai/api/mcp/auth_callback", "http://127.0.0.1:33418", "http://localhost:6274/oauth/callback"]
  description = "Redirect URIs used by MCP clients (Claude, VS Code, Inspector). Verify current values per client."
}
variable "preauthorized_client_ids" {
  type        = list(string)
  default     = []
  description = "Client app IDs pre-authorized for the mcp.access scope (e.g. Azure CLI, VS Code). Verify IDs."
}
variable "role_assignments" {
  type = map(object({
    role                = string
    principal_object_id = string
  }))
  default = {}
}
variable "app_owners" {
  type        = list(string)
  default     = []
  description = "Extra owners (object IDs) of the Entra app registration. The deploying identity is always an owner."
}
variable "allow_app_tokens" {
  type        = bool
  default     = false
  description = "Accept app-only tokens (needed by the e2e test principal). Keep false in prod."
}
variable "custom_domain" {
  type    = string
  default = null
}
variable "min_replicas" {
  type    = number
  default = 1
}
variable "max_replicas" {
  type    = number
  default = 5
}
variable "log_retention_days" {
  type    = number
  default = 30
}
variable "enable_app_insights" {
  type    = bool
  default = false
}
variable "enable_redis" {
  type    = bool
  default = false
}
variable "ingress_allowed_ip_ranges" {
  type    = list(string)
  default = []
}
variable "key_vault_allowed_ip_ranges" {
  type    = list(string)
  default = []
}
variable "denial_alert_threshold" {
  type        = number
  default     = 25
  description = "Alert when more than this many denied tool calls happen in 15 minutes."
}
variable "alert_email" {
  type    = string
  default = null
}
