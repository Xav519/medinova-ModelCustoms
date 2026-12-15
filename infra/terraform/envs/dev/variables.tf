variable "account_id" {
  description = "Workload (member) account ID. Never the management account (CLAUDE.md D-8)."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "account_id must be a 12-digit AWS account ID."
  }
}

variable "aws_profile" {
  description = "AWS CLI profile (IAM Identity Center, ModelCustomsDeployer permission set)."
  type        = string
  default     = "model-customs"
}

variable "region" {
  description = "AWS Region for every project resource."
  type        = string
  default     = "us-east-1"
}

variable "prefix" {
  description = "Name prefix of every resource. The deployer can only manage resources with this prefix."
  type        = string
  default     = "model-customs"
}

# --- Network -----------------------------------------------------------------

variable "enable_test_network" {
  description = "Create the interface VPC endpoints (billed hourly). Only true during test sessions (hard rule 11)."
  type        = bool
  default     = false
}

variable "interface_endpoint_services" {
  description = "Interface endpoint service suffixes created when enable_test_network is true. Trimmed to what Phase 4 proves necessary."
  type        = list(string)
  default     = ["ecr.api", "ecr.dkr", "logs"]
}

variable "availability_zone" {
  description = "Single AZ for the private subnet and interface endpoints. Null picks the first available AZ."
  type        = string
  default     = null
}

variable "vpc_cidr" {
  description = "CIDR block of the isolated VPC."
  type        = string
  default     = "10.40.0.0/16"
}

variable "private_subnet_cidr" {
  description = "CIDR block of the single private subnet."
  type        = string
  default     = "10.40.1.0/24"
}

# --- Serving (D-12) --------------------------------------------------------

variable "serving_backend" {
  description = "Model server backend: cpu (default while GPU quotas are 0) or gpu (CLAUDE.md D-12)."
  type        = string
  default     = "cpu"

  validation {
    condition     = contains(["cpu", "gpu"], var.serving_backend)
    error_message = "serving_backend must be \"cpu\" or \"gpu\"."
  }
}

variable "serving_instance_types" {
  description = "SageMaker endpoint instance type per backend. Must stay inside the bootstrap allow-list."
  type        = map(string)
  default = {
    cpu = "ml.c7i.2xlarge"
    gpu = "ml.g5.xlarge"
  }
}

# --- Storage -----------------------------------------------------------------

variable "staging_retention_days" {
  description = "Days before staged model copies (quarantine staging/ prefix) expire."
  type        = number
  default     = 30
}

variable "noncurrent_version_retention_days" {
  description = "Days before noncurrent object versions expire in every project bucket."
  type        = number
  default     = 30
}

variable "force_destroy_buckets" {
  description = "Let terraform destroy empty the buckets (project definition of done: destroy removes everything)."
  type        = bool
  default     = true
}

variable "deployer_role_name_pattern" {
  description = "IAM role name pattern of the ModelCustomsDeployer SSO role. It may delete (never write) staged files, for teardown."
  type        = string
  default     = "AWSReservedSSO_ModelCustomsDeployer_*"
}

# --- Budget (D-9) -------------------------------------------------------------

variable "monthly_budget_usd" {
  description = "Monthly AWS Budget limit in USD (CLAUDE.md D-9)."
  type        = number
  default     = 40
}

variable "budget_alert_emails" {
  description = "Email addresses for budget alerts. Set in the gitignored terraform.tfvars."
  type        = list(string)

  validation {
    condition     = length(var.budget_alert_emails) > 0
    error_message = "Provide at least one budget alert email."
  }
}
