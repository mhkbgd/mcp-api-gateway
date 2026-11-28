variable "name" {
  type        = string
  description = "Globally unique, alphanumeric only."
  validation {
    condition     = can(regex("^[a-zA-Z0-9]{5,50}$", var.name))
    error_message = "ACR names are 5-50 alphanumeric characters."
  }
}
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "sku" {
  type        = string
  default     = "Standard"
  description = "Standard, or Premium when using private endpoints."
}
variable "public_network_access_enabled" {
  type    = bool
  default = true
}
variable "tags" {
  type    = map(string)
  default = {}
}
