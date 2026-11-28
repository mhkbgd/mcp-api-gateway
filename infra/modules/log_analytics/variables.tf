variable "name" { type = string }
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "retention_days" {
  type        = number
  default     = 30
  description = "Workspace retention. Set per your audit/compliance requirements."
}
variable "daily_quota_gb" {
  type        = number
  default     = -1
  description = "Daily ingestion cap in GB (-1 = unlimited)."
}
variable "enable_app_insights" {
  type    = bool
  default = false
}
variable "tags" {
  type    = map(string)
  default = {}
}
