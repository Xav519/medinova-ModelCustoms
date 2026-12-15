output "data_key_arn" {
  description = "Customer managed KMS key for S3, logs, SageMaker volumes and ECR."
  value       = module.kms.data_key_arn
}

output "vpc_id" {
  value = module.network.vpc_id
}

output "private_subnet_id" {
  value = module.network.private_subnet_id
}

output "model_security_group_id" {
  description = "Security group for the SageMaker endpoint (Phase 4)."
  value       = module.network.model_security_group_id
}

output "test_network_enabled" {
  value = var.enable_test_network
}

output "interface_endpoint_ids" {
  value = module.network.interface_endpoint_ids
}

output "bucket_names" {
  value = module.storage.bucket_names
}

output "intake_role_arn" {
  value = module.iam.intake_role_arn
}

output "serving_backend" {
  value = var.serving_backend
}

output "serving_instance_type" {
  description = "Endpoint instance type for the selected backend (used by make quota-check)."
  value       = local.serving_instance_type
}
