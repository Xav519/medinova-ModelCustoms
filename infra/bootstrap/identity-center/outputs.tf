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

output "member_guardrails_scp_id" {
  description = "ID of the SCP attached to the workload account."
  value       = aws_organizations_policy.member_guardrails.id
}

output "org_trail_arn" {
  description = "Organization CloudTrail trail (management account)."
  value       = aws_cloudtrail.org.arn
}

output "org_trail_bucket" {
  description = "S3 bucket holding organization trail logs (management account)."
  value       = aws_s3_bucket.org_trail.id
}
