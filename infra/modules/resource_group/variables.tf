variable "name" {
  type        = string
  description = "Resource group name."
}
variable "location" {
  type        = string
  description = "Azure region."
}
variable "tags" {
  type        = map(string)
  default     = {}
  description = "Tags applied to the resource group."
}
