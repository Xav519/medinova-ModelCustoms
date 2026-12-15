provider "aws" {
  region  = var.region
  profile = var.aws_profile

  # Refuse to run against any other account (for example the management
  # account). The real ID lives only in the gitignored terraform.tfvars.
  allowed_account_ids = [var.account_id]

  # The deployer can only create KMS keys tagged Project=<prefix> (D-8).
  default_tags {
    tags = {
      Project   = var.prefix
      ManagedBy = "terraform"
      Stack     = "model-customs-main"
    }
  }
}
