# One IAM role per pipeline component (hard rule 15). Every role carries the
# ModelCustomsBoundary permissions boundary: the deployer cannot create a
# role without it (D-8), and the boundary caps the role even if its own
# policy is too broad.

variable "name" {
  description = "Full role name; must start with the project prefix."
  type        = string
}

variable "description" {
  type = string
}

variable "trusted_service" {
  description = "AWS service principal allowed to assume the role, e.g. lambda.amazonaws.com."
  type        = string
}

variable "account_id" {
  type = string
}

variable "boundary_policy_arn" {
  type = string
}

variable "policy_json" {
  description = "Least-privilege inline policy document (JSON)."
  type        = string
}

data "aws_iam_policy_document" "trust" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = [var.trusted_service]
    }
    # Confused-deputy protection: only this account's resources can make the
    # service assume the role.
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

resource "aws_iam_role" "this" {
  name                 = var.name
  description          = var.description
  assume_role_policy   = data.aws_iam_policy_document.trust.json
  permissions_boundary = var.boundary_policy_arn
  max_session_duration = 3600
}

resource "aws_iam_role_policy" "this" {
  name   = "${var.name}-policy"
  role   = aws_iam_role.this.id
  policy = var.policy_json
}

output "arn" {
  value = aws_iam_role.this.arn
}

output "name" {
  value = aws_iam_role.this.name
}
