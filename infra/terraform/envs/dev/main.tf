locals {
  serving_instance_type = var.serving_instance_types[var.serving_backend]
}

module "kms" {
  source     = "../../modules/kms"
  prefix     = var.prefix
  region     = var.region
  account_id = var.account_id
}

module "network" {
  source                      = "../../modules/network"
  prefix                      = var.prefix
  region                      = var.region
  vpc_cidr                    = var.vpc_cidr
  private_subnet_cidr         = var.private_subnet_cidr
  availability_zone           = var.availability_zone
  enable_test_network         = var.enable_test_network
  interface_endpoint_services = var.interface_endpoint_services
}

module "iam" {
  source       = "../../modules/iam"
  prefix       = var.prefix
  region       = var.region
  account_id   = var.account_id
  data_key_arn = module.kms.data_key_arn

  quarantine_bucket_arn = module.storage.bucket_arns["quarantine"]
  evidence_bucket_arn   = module.storage.bucket_arns["evidence"]
}

module "storage" {
  source                            = "../../modules/storage"
  prefix                            = var.prefix
  account_id                        = var.account_id
  data_key_arn                      = module.kms.data_key_arn
  staging_retention_days            = var.staging_retention_days
  noncurrent_version_retention_days = var.noncurrent_version_retention_days
  force_destroy                     = var.force_destroy_buckets

  # Role names are deterministic, so the bucket policy can reference the
  # intake role without a dependency cycle with the iam module.
  staging_writer_role_arn     = "arn:aws:iam::${var.account_id}:role/${var.prefix}-intake"
  staging_deleter_arn_pattern = "arn:aws:iam::${var.account_id}:role/aws-reserved/sso.amazonaws.com/*${var.deployer_role_name_pattern}"
}

module "budgets" {
  source             = "../../modules/budgets"
  prefix             = var.prefix
  monthly_budget_usd = var.monthly_budget_usd
  alert_emails       = var.budget_alert_emails
}
