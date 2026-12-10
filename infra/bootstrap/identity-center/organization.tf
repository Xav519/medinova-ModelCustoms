# ---------------------------------------------------------------------------
# Organization-level guardrails, applied from the management account.
#
# The workload runs in a dedicated member account (var.target_account_id),
# never in the management account: SCPs do not apply to the management
# account, and a separate account limits the blast radius.
#
# One-time prerequisite (no Terraform resource exists for it, and importing
# aws_organizations_organization would put Identity Center's trusted access
# under this state): enable the SCP policy type on the root.
#   aws organizations enable-policy-type --root-id <root-id> \
#     --policy-type SERVICE_CONTROL_POLICY
# A check block below warns at plan time until that is done.
# ---------------------------------------------------------------------------

data "aws_organizations_organization" "this" {}

data "aws_caller_identity" "management" {}

locals {
  org_root = data.aws_organizations_organization.this.roots[0]

  scp_enabled = anytrue([
    for t in local.org_root.policy_types :
    t.type == "SERVICE_CONTROL_POLICY" && t.status == "ENABLED"
  ])

  management_account_id = data.aws_caller_identity.management.account_id
  org_trail_name        = "${var.prefix}-org-trail"
  org_trail_arn         = "arn:aws:cloudtrail:${var.region}:${local.management_account_id}:trail/${local.org_trail_name}"
  org_trail_bucket      = "${var.prefix}-org-trail-${local.management_account_id}"
}

# ---------------------------------------------------------------------------
# Service Control Policy on the member account (reviewed and approved).
# Statements: region lock to var.region (global services and Bedrock US
# cross-Region inference profiles still work), no leaving the organization,
# no CloudTrail tampering, no NAT gateways, no IAM users or access keys.
# OrganizationAccountAccessRole is the break-glass exception for the region
# and CloudTrail statements only.
# ---------------------------------------------------------------------------
resource "aws_organizations_policy" "member_guardrails" {
  name        = "${var.prefix}-member-guardrails"
  description = "Guardrails for the Model Customs workload account."
  type        = "SERVICE_CONTROL_POLICY"
  content     = templatefile("${path.module}/scp/model-customs-guardrails.json.tftpl", { region = var.region })
}

resource "aws_organizations_policy_attachment" "member_guardrails" {
  policy_id = aws_organizations_policy.member_guardrails.id
  target_id = var.target_account_id
}

# Warns at plan time (without blocking the rest of the plan) if the SCP
# policy type is not enabled yet; the attachment would then fail on apply.
check "scp_policy_type_enabled" {
  assert {
    condition     = local.scp_enabled
    error_message = "SCPs are not enabled on the organization root. Run: aws organizations enable-policy-type --root-id ${local.org_root.id} --policy-type SERVICE_CONTROL_POLICY"
  }
}

# ---------------------------------------------------------------------------
# Centralized root access: member accounts have no root credentials (accounts
# created by Organizations start without them) and cannot recover them. The
# management account can run scoped privileged root tasks (sts:AssumeRoot),
# including "allow password recovery" if a root-only task is ever needed.
# ---------------------------------------------------------------------------
resource "aws_organizations_aws_service_access" "iam" {
  service_principal = "iam.amazonaws.com"
}

resource "aws_iam_organizations_features" "root_access" {
  enabled_features = ["RootCredentialsManagement", "RootSessions"]

  depends_on = [aws_organizations_aws_service_access.iam]
}

# ---------------------------------------------------------------------------
# Organization trail (management events, all Regions, all accounts).
# Member accounts cannot modify an organization trail; the SCP adds a second
# lock. The first copy of management events is free; only S3 storage costs.
#
# Encryption: SSE-S3, not a KMS CMK. This bucket lives in the management
# account, outside the project stack, and a CMK would add about $1/month to
# a $40 total budget (D-9). Accepted trade-off; switch to SSE-KMS if needed.
# ---------------------------------------------------------------------------
resource "aws_organizations_aws_service_access" "cloudtrail" {
  service_principal = "cloudtrail.amazonaws.com"
}

resource "aws_s3_bucket" "org_trail" {
  bucket = local.org_trail_bucket
}

resource "aws_s3_bucket_public_access_block" "org_trail" {
  bucket                  = aws_s3_bucket.org_trail.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "org_trail" {
  bucket = aws_s3_bucket.org_trail.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_versioning" "org_trail" {
  bucket = aws_s3_bucket.org_trail.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "org_trail" {
  bucket = aws_s3_bucket.org_trail.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "org_trail" {
  bucket = aws_s3_bucket.org_trail.id

  rule {
    id     = "expire-trail-logs"
    status = "Enabled"
    filter {}

    expiration {
      days = var.org_trail_retention_days
    }
    noncurrent_version_expiration {
      noncurrent_days = 30
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

data "aws_iam_policy_document" "org_trail_bucket" {
  statement {
    sid       = "AWSCloudTrailAclCheck"
    effect    = "Allow"
    actions   = ["s3:GetBucketAcl"]
    resources = [aws_s3_bucket.org_trail.arn]
    principals {
      type        = "Service"
      identifiers = ["cloudtrail.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceArn"
      values   = [local.org_trail_arn]
    }
  }

  # Organization trails write under both the management account ID and the
  # organization ID prefixes (AWS documented bucket policy).
  statement {
    sid     = "AWSCloudTrailWrite"
    effect  = "Allow"
    actions = ["s3:PutObject"]
    resources = [
      "${aws_s3_bucket.org_trail.arn}/AWSLogs/${local.management_account_id}/*",
      "${aws_s3_bucket.org_trail.arn}/AWSLogs/${data.aws_organizations_organization.this.id}/*",
    ]
    principals {
      type        = "Service"
      identifiers = ["cloudtrail.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "s3:x-amz-acl"
      values   = ["bucket-owner-full-control"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceArn"
      values   = [local.org_trail_arn]
    }
  }

  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.org_trail.arn, "${aws_s3_bucket.org_trail.arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "org_trail" {
  bucket = aws_s3_bucket.org_trail.id
  policy = data.aws_iam_policy_document.org_trail_bucket.json

  depends_on = [aws_s3_bucket_public_access_block.org_trail]
}

resource "aws_cloudtrail" "org" {
  name                          = local.org_trail_name
  s3_bucket_name                = aws_s3_bucket.org_trail.id
  is_organization_trail         = true
  is_multi_region_trail         = true
  include_global_service_events = true
  enable_log_file_validation    = true

  depends_on = [
    aws_organizations_aws_service_access.cloudtrail,
    aws_s3_bucket_policy.org_trail,
  ]
}
