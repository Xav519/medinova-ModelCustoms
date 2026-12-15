# Component roles. Phase 1 creates only the intake role, because the
# quarantine bucket policy (D-10) names it as the sole writer of staging/.
# Every other component gets its role in the phase that builds it, so no
# role exists before its policy can be written precisely.

locals {
  boundary_policy_arn = "arn:aws:iam::${var.account_id}:policy/${var.boundary_policy_name}"
}

# --- Intake (step 0, D-10) ---------------------------------------------------
# Reads the uploaded candidate (any version), writes the run-scoped staged
# copy and the intake record. Cannot read or write anything else.

data "aws_iam_policy_document" "intake" {
  statement {
    sid       = "ReadIncomingCandidates"
    effect    = "Allow"
    actions   = ["s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${var.quarantine_bucket_arn}/incoming/*"]
  }

  statement {
    sid       = "ListIncomingAndStaging"
    effect    = "Allow"
    actions   = ["s3:ListBucket"]
    resources = [var.quarantine_bucket_arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["incoming/*", "staging/*"]
    }
  }

  statement {
    sid       = "WriteAndVerifyStagedCopy"
    effect    = "Allow"
    actions   = ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"]
    resources = ["${var.quarantine_bucket_arn}/staging/*"]
  }

  statement {
    sid       = "WriteIntakeRecord"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${var.evidence_bucket_arn}/runs/*"]
  }

  # S3 calls KMS on the role's behalf; kms:ViaService keeps the key usable
  # only through S3 in this Region.
  statement {
    sid       = "UseDataKeyThroughS3"
    effect    = "Allow"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey"]
    resources = [var.data_key_arn]
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["s3.${var.region}.amazonaws.com"]
    }
  }

  # The function's own log group only (created with the Lambda in Phase 7).
  statement {
    sid     = "WriteOwnLogs"
    effect  = "Allow"
    actions = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [
      "arn:aws:logs:${var.region}:${var.account_id}:log-group:/aws/lambda/${var.prefix}-intake:*",
    ]
  }
}

module "intake_role" {
  source              = "./component_role"
  name                = "${var.prefix}-intake"
  description         = "Model Customs intake: hash candidate files, write the write-protected staged copy (D-10)"
  trusted_service     = "lambda.amazonaws.com"
  account_id          = var.account_id
  boundary_policy_arn = local.boundary_policy_arn
  policy_json         = data.aws_iam_policy_document.intake.json
}
