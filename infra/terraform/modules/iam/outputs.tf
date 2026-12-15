output "intake_role_arn" {
  value = module.intake_role.arn
}

output "boundary_policy_arn" {
  value = local.boundary_policy_arn
}
