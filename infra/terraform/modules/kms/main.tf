# One customer managed key for project data at rest (hard rule 17):
# S3 buckets, CloudWatch log groups, SageMaker volumes and ECR.
# The attestation signing key (asymmetric, D-10) is separate and arrives in
# Phase 7 only, to avoid its monthly charge until it is needed.

locals {
  # Log groups the project may create (same patterns as the deployer policy).
  project_log_group_arns = [
    "arn:aws:logs:${var.region}:${var.account_id}:log-group:/aws/lambda/${var.prefix}-*",
    "arn:aws:logs:${var.region}:${var.account_id}:log-group:/aws/codebuild/${var.prefix}-*",
    "arn:aws:logs:${var.region}:${var.account_id}:log-group:/aws/sagemaker/Endpoints/${var.prefix}-*",
    "arn:aws:logs:${var.region}:${var.account_id}:log-group:/aws/vendedlogs/states/${var.prefix}-*",
    "arn:aws:logs:${var.region}:${var.account_id}:log-group:/${var.prefix}/*",
  ]
}

data "aws_iam_policy_document" "data_key" {
  # Delegate key access to IAM in this account. This is the AWS default key
  # policy statement: "kms:*" and Resource "*" are required by the key policy
  # grammar (Resource "*" means "this key"). Who may use the key is then
  # decided by IAM policies, which are least privilege and capped by the
  # ModelCustomsBoundary permissions boundary.
  statement {
    sid       = "EnableIamPoliciesInThisAccount"
    effect    = "Allow"
    actions   = ["kms:*"]
    resources = ["*"]
    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${var.account_id}:root"]
    }
  }

  # CloudWatch Logs encrypts log groups with the key itself, so it needs a
  # key policy grant. Limited to the project's log groups through the
  # encryption context.
  statement {
    sid    = "AllowCloudWatchLogsForProjectLogGroups"
    effect = "Allow"
    actions = [
      "kms:Encrypt",
      "kms:Decrypt",
      "kms:ReEncrypt*",
      "kms:GenerateDataKey*",
      "kms:Describe*",
    ]
    resources = ["*"]
    principals {
      type        = "Service"
      identifiers = ["logs.${var.region}.amazonaws.com"]
    }
    condition {
      test     = "ArnLike"
      variable = "kms:EncryptionContext:aws:logs:arn"
      values   = local.project_log_group_arns
    }
  }
}

resource "aws_kms_key" "data" {
  description             = "${var.prefix}: data at rest (S3, logs, SageMaker volumes, ECR)"
  key_usage               = "ENCRYPT_DECRYPT"
  enable_key_rotation     = true
  rotation_period_in_days = 365
  deletion_window_in_days = 7
  policy                  = data.aws_iam_policy_document.data_key.json
}

resource "aws_kms_alias" "data" {
  name          = "alias/${var.prefix}-data"
  target_key_id = aws_kms_key.data.key_id
}
