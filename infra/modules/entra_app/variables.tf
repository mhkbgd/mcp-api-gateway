variable "display_name" { type = string }
variable "owners" {
  type    = list(string)
  default = []
}
variable "app_roles" {
  type = map(object({
    id          = string
    description = string
  }))
  description = "App roles keyed by value, with stable UUIDs: { \"Pets.Reader\" = { id = \"...\", description = \"...\" } }."
}
variable "web_redirect_uris" {
  type        = list(string)
  description = "Landing page callback(s): https://<host>/auth/callback."
}
variable "public_client_redirect_uris" {
  type        = list(string)
  default     = []
  description = "Redirect URIs used by MCP clients with the pre-registered client ID (verify per client)."
}
variable "allow_public_client_flows" {
  type        = bool
  default     = true
  description = "Allow MCP clients to redeem codes with PKCE and no client secret."
}
variable "emit_group_claims" {
  type        = bool
  default     = false
  description = "Emit groups assigned to the app in tokens. Prefer app roles (groups overage at 200)."
}
variable "preauthorized_client_ids" {
  type        = list(string)
  default     = []
  description = "Client app IDs pre-authorized for mcp.access (e.g. Azure CLI 04b07795-8ddb-461a-bbee-02f9e1bf7b46). Verify IDs."
}
variable "role_assignments" {
  type = map(object({
    role                = string
    principal_object_id = string
  }))
  default     = {}
  description = "Optional demo assignments of users/groups to app roles."
}
