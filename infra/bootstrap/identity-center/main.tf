locals {
  tags = {
    Project   = var.prefix
    ManagedBy = "terraform"
    Component = "bootstrap-identity-center"
  }

  boundary_policy_name = "ModelCustomsBoundary"
  boundary_policy_arn  = "arn:aws:iam::${var.target_account_id}:policy/${local.boundary_policy_name}"

  # The deployer policy is too large for one document (inline limit 10,240
  # non-whitespace characters), so it is split: an inline policy (IAM, KMS,
  # guardrails) plus these customer managed policies in the workload account.
  # Names deliberately sit outside the "model-customs-*" prefix the deployer
  # manages, so the deployer cannot edit its own permissions.
  deployer_managed_policies = {
    ModelCustomsDeployerPlatform = data.aws_iam_policy_document.deployer_platform.json
    ModelCustomsDeployerMlops    = data.aws_iam_policy_document.deployer_mlops.json
  }
  deployer_managed_policy_arns = [
    for name in keys(local.deployer_managed_policies) : "arn:aws:iam::${var.target_account_id}:policy/${name}"
  ]
}

data "aws_ssoadmin_instances" "this" {}

locals {
  sso_instance_arn  = tolist(data.aws_ssoadmin_instances.this.arns)[0]
  identity_store_id = tolist(data.aws_ssoadmin_instances.this.identity_store_ids)[0]
}

data "aws_identitystore_user" "deployer" {
  identity_store_id = local.identity_store_id

  alternate_identifier {
    unique_attribute {
      attribute_path  = "UserName"
      attribute_value = var.identity_center_user_name
    }
  }
}

# ---------------------------------------------------------------------------
# Permissions boundary, created in the workload account.
# Every IAM role that the project's Terraform creates MUST carry this
# boundary (enforced by the deployer policy). Even if a workload role policy
# is written too broadly, it can never exceed this ceiling.
# ---------------------------------------------------------------------------
resource "aws_iam_policy" "boundary" {
  provider = aws.target

  name        = local.boundary_policy_name
  description = "Permissions boundary for every Model Customs workload role (ceiling, not a grant)."
  policy      = data.aws_iam_policy_document.boundary.json
}

# ---------------------------------------------------------------------------
# Permission set used by the human operator (you) through `aws configure sso`.
# Short-lived credentials only; no IAM user, no access keys.
# ---------------------------------------------------------------------------
resource "aws_ssoadmin_permission_set" "deployer" {
  name             = "ModelCustomsDeployer"
  description      = "Least-privilege deployer for the Model Customs project"
  instance_arn     = local.sso_instance_arn
  session_duration = var.session_duration
}

resource "aws_ssoadmin_permission_set_inline_policy" "deployer" {
  instance_arn       = local.sso_instance_arn
  permission_set_arn = aws_ssoadmin_permission_set.deployer.arn
  inline_policy      = data.aws_iam_policy_document.deployer.json
}

# Customer managed policies, created in the workload account. A permission
# set references them by name, so they must exist before provisioning.
resource "aws_iam_policy" "deployer" {
  provider = aws.target
  for_each = local.deployer_managed_policies

  name        = each.key
  description = "ModelCustomsDeployer permission set, managed part (attached by Identity Center)."
  policy      = each.value
}

resource "aws_ssoadmin_customer_managed_policy_attachment" "deployer" {
  for_each = aws_iam_policy.deployer

  instance_arn       = local.sso_instance_arn
  permission_set_arn = aws_ssoadmin_permission_set.deployer.arn

  customer_managed_policy_reference {
    name = each.value.name
    path = "/"
  }
}

resource "aws_ssoadmin_account_assignment" "deployer" {
  instance_arn       = local.sso_instance_arn
  permission_set_arn = aws_ssoadmin_permission_set.deployer.arn

  principal_type = "USER"
  principal_id   = data.aws_identitystore_user.deployer.user_id

  target_type = "AWS_ACCOUNT"
  target_id   = var.target_account_id

  # All policies must exist before the assignment provisions the role.
  depends_on = [
    aws_ssoadmin_permission_set_inline_policy.deployer,
    aws_ssoadmin_customer_managed_policy_attachment.deployer,
  ]
}
