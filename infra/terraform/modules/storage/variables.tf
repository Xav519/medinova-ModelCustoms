variable "prefix" {
  type = string
}

variable "account_id" {
  type = string
}

variable "data_key_arn" {
  type = string
}

variable "staging_retention_days" {
  type = number
}

variable "noncurrent_version_retention_days" {
  type = number
}

variable "force_destroy" {
  type = bool
}

variable "staging_writer_role_arn" {
  description = "The only principal allowed to write under quarantine/staging/ (the intake role, D-10)."
  type        = string
}

variable "staging_deleter_arn_pattern" {
  description = "ARN pattern of the principal allowed to delete (never write) staged files, for teardown."
  type        = string
}
