variable "name" { type = string }
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "log_analytics_workspace_id" { type = string }
variable "infrastructure_subnet_id" {
  type        = string
  default     = null
  description = "Optional VNet integration (/27 or larger subnet delegated to Microsoft.App/environments)."
}
variable "internal_only" {
  type        = bool
  default     = false
  description = "Internal load balancer only (requires infrastructure_subnet_id)."
}
variable "tags" {
  type    = map(string)
  default = {}
}
