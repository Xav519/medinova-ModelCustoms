variable "prefix" {
  type = string
}

variable "region" {
  type = string
}

variable "account_id" {
  type = string
}

variable "data_key_arn" {
  type = string
}

variable "quarantine_bucket_arn" {
  type = string
}

variable "evidence_bucket_arn" {
  type = string
}

variable "boundary_policy_name" {
  description = "Permissions boundary created by the Identity Center bootstrap (D-8)."
  type        = string
  default     = "ModelCustomsBoundary"
}
