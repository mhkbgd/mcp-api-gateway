variable "name" { type = string }
variable "resource_group_name" { type = string }
variable "container_app_environment_id" { type = string }
variable "identity_id" { type = string }
variable "registry_server" { type = string }
variable "image" {
  type        = string
  default     = "mcr.microsoft.com/k8se/quickstart:latest"
  description = "Bootstrap image for the first apply; the deploy workflow rolls out the real image."
}
variable "cpu" {
  type    = number
  default = 0.5
}
variable "memory" {
  type    = string
  default = "1Gi"
}
variable "min_replicas" {
  type        = number
  default     = 1
  description = "Keep >= 1 to avoid cold-start auth failures."
}
variable "max_replicas" {
  type    = number
  default = 5
}
variable "scale_concurrent_requests" {
  type    = number
  default = 50
}
variable "env" {
  type        = map(string)
  default     = {}
  description = "Non-secret environment variables. Secrets come from Key Vault at runtime."
}
variable "allowed_ip_ranges" {
  type        = list(string)
  default     = []
  description = "Optional ingress IP allow-list (CIDR)."
}
variable "custom_domain" {
  type    = string
  default = null
}
variable "tags" {
  type    = map(string)
  default = {}
}
