terraform {
  required_version = ">= 1.14.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "= 6.75.0"
    }
  }

  # Local state on purpose: a remote S3 backend would need a bucket that
  # exists before this stack (chicken and egg) and adds cost for a single
  # operator. The state file is gitignored and holds no secrets.
}
