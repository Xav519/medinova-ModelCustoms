output "permission_set_arn" {
  description = "ARN of the ModelCustomsDeployer permission set."
  value       = aws_ssoadmin_permission_set.deployer.arn
}

output "boundary_policy_arn" {
  description = "Permissions boundary every project role must carry (pass it to infra/terraform as var.permissions_boundary_arn)."
  value       = aws_iam_policy.boundary.arn
}

output "next_step" {
  description = "How to configure the CLI profile."
  value       = "Run: aws configure sso --profile model-customs (choose role ModelCustomsDeployer, account ${var.target_account_id}, region ${var.region})"
}
