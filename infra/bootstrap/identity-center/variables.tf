variable "identity_center_region" {
  description = "Region where the IAM Identity Center instance lives."
  type        = string
  default     = "us-east-1"
}

variable "region" {
  description = "Region where Model Customs is deployed."
  type        = string
  default     = "us-east-1"
}

variable "sso_admin_profile" {
  description = "AWS CLI profile with admin rights on IAM Identity Center. Used once, for this bootstrap only."
  type        = string
}

variable "target_profile" {
  description = "AWS CLI profile with admin rights in the workload account, used once for this bootstrap (e.g. a profile that assumes OrganizationAccountAccessRole)."
  type        = string
}

variable "target_account_id" {
  description = "12-digit ID of the dedicated workload (member) account. Never the management account."
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.target_account_id))
    error_message = "target_account_id must be a 12-digit AWS account ID."
  }
}

variable "identity_center_user_name" {
  description = "Identity Center user name that gets the ModelCustomsDeployer permission set."
  type        = string
}

variable "prefix" {
  description = "Name prefix every project resource uses. The deployer can only manage resources with this prefix."
  type        = string
  default     = "model-customs"
}

variable "session_duration" {
  description = "Permission set session duration (ISO 8601)."
  type        = string
  default     = "PT4H"
}

variable "allowed_sagemaker_instance_types" {
  description = "Only these instance types can be used for endpoints and training jobs (cost guardrail)."
  type        = list(string)
  default     = ["ml.c7i.2xlarge", "ml.g5.xlarge"] # CPU default while GPU quotas are 0 (CLAUDE.md D-12)
}

variable "bedrock_judge_model_ids" {
  description = "Bedrock base model IDs the deployer may invoke locally (PyRIT judge/attacker). Verified ACTIVE in us-east-1 on 2026-12-09."
  type        = list(string)
  default     = ["anthropic.claude-haiku-5-5"]
}

variable "bedrock_inference_profile_ids" {
  description = "Bedrock inference profile IDs the deployer may invoke. Verified ACTIVE in us-east-1 on 2026-12-09."
  type        = list(string)
  default     = ["us.anthropic.claude-haiku-5-5"]
}

variable "org_trail_retention_days" {
  description = "Days to keep organization trail logs in S3 before they expire."
  type        = number
  default     = 365
}
