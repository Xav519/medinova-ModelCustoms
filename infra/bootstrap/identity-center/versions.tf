terraform {
  required_version = ">= 1.14.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "= 6.74.0"
    }
  }
}

# Provider for the account that hosts the IAM Identity Center instance
# (usually the AWS Organizations management account).
provider "aws" {
  region  = var.identity_center_region
  profile = var.sso_admin_profile

  default_tags {
    tags = local.tags
  }
}

# Provider for the workload account where Model Customs is deployed.
# It can be the same account as above (same profile).
provider "aws" {
  alias   = "target"
  region  = var.region
  profile = var.target_profile

  default_tags {
    tags = local.tags
  }
}
