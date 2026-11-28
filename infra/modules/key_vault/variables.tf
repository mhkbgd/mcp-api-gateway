variable "name" {
  type = string
  validation {
    condition     = can(regex("^[a-zA-Z][a-zA-Z0-9-]{1,22}[a-zA-Z0-9]$", var.name))
    error_message = "Key Vault names are 3-24 characters: letters, digits and hyphens."
  }
}
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "tenant_id" { type = string }
variable "soft_delete_retention_days" {
  type    = number
  default = 7
}
variable "purge_protection_enabled" {
  type        = bool
  default     = false
  description = "Enable in prod."
}
variable "public_network_access_enabled" {
  type    = bool
  default = true
}
variable "allowed_ip_ranges" {
  type        = list(string)
  default     = []
  description = "If non-empty, the firewall denies everything else (Azure services bypass)."
}
variable "managed_secrets" {
  type        = map(string)
  default     = {}
  sensitive   = true
  description = "Additional Terraform-owned secrets (name => value), e.g. landing-client-secret."
}
variable "tags" {
  type    = map(string)
  default = {}
}
