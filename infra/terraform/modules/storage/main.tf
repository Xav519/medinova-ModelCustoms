# Project buckets (hard rule 17, D-10).
#
#   quarantine  incoming/<model>/...      candidate uploads (EventBridge trigger)
#               staging/<run-id>/...      intake's write-protected copy that
#                                         every later step reads (D-10)
#   approved    promoted models only      (write restriction to the promotion
#                                         role is added in Phase 7, with the role)
#   evidence    runs/<run-id>/...         scan results, reports, SBOMs,
#                                         attestations
#
# Every bucket: KMS CMK with bucket keys, versioning, all public access
# blocked, ACLs disabled, TLS only, no other encryption key accepted.

locals {
  buckets = {
    quarantine = "${var.prefix}-quarantine-${var.account_id}"
    approved   = "${var.prefix}-approved-${var.account_id}"
    evidence   = "${var.prefix}-evidence-${var.account_id}"
  }
}

resource "aws_s3_bucket" "this" {
  for_each      = local.buckets
  bucket        = each.value
  force_destroy = var.force_destroy
  tags          = { Purpose = each.key }
}

resource "aws_s3_bucket_ownership_controls" "this" {
  for_each = aws_s3_bucket.this
  bucket   = each.value.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "this" {
  for_each                = aws_s3_bucket.this
  bucket                  = each.value.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "this" {
  for_each = aws_s3_bucket.this
  bucket   = each.value.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "this" {
  for_each = aws_s3_bucket.this
  bucket   = each.value.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = var.data_key_arn
    }
    bucket_key_enabled = true # fewer KMS requests, lower cost
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "this" {
  for_each = aws_s3_bucket.this
  bucket   = each.value.id

  rule {
    id     = "expire-noncurrent-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = var.noncurrent_version_retention_days
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  dynamic "rule" {
    for_each = each.key == "quarantine" ? [1] : []
    content {
      id     = "expire-staged-copies"
      status = "Enabled"
      filter {
        prefix = "staging/"
      }
      expiration {
        days = var.staging_retention_days
      }
    }
  }

  depends_on = [aws_s3_bucket_versioning.this]
}

# EventBridge receives quarantine events; the rule that starts the pipeline
# on incoming/ uploads arrives in Phase 7.
resource "aws_s3_bucket_notification" "quarantine" {
  bucket      = aws_s3_bucket.this["quarantine"].id
  eventbridge = true
}

# --- Bucket policies -------------------------------------------------------

data "aws_iam_policy_document" "bucket" {
  for_each = aws_s3_bucket.this

  # Deny statements need Principal "*" so they apply to every caller.
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [each.value.arn, "${each.value.arn}/*"]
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

  statement {
    sid       = "DenyNonKmsEncryption"
    effect    = "Deny"
    actions   = ["s3:PutObject"]
    resources = ["${each.value.arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    # Only when the header is sent: uploads without it get the bucket default
    # (this key). "...IfExists" would match absent headers in a Deny and
    # block every normal upload.
    condition {
      test     = "Null"
      variable = "s3:x-amz-server-side-encryption"
      values   = ["false"]
    }
    condition {
      test     = "StringNotEquals"
      variable = "s3:x-amz-server-side-encryption"
      values   = ["aws:kms"]
    }
  }

  statement {
    sid       = "DenyOtherKmsKeys"
    effect    = "Deny"
    actions   = ["s3:PutObject"]
    resources = ["${each.value.arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    # Only when the header is sent: uploads without it get the bucket default
    # (this key). "...IfExists" would match absent headers in a Deny and
    # block every normal upload.
    condition {
      test     = "Null"
      variable = "s3:x-amz-server-side-encryption-aws-kms-key-id"
      values   = ["false"]
    }
    condition {
      test     = "StringNotEquals"
      variable = "s3:x-amz-server-side-encryption-aws-kms-key-id"
      values   = [var.data_key_arn]
    }
  }

  # D-10: only the intake role can write the staged copy that scans,
  # CreateModel and the verdict read. Nobody else, the deployer included,
  # can swap a staged file after intake has hashed it.
  dynamic "statement" {
    for_each = each.key == "quarantine" ? [1] : []
    content {
      sid    = "StagingWritableByIntakeOnly"
      effect = "Deny"
      actions = [
        "s3:PutObject",
        "s3:PutObjectTagging",
        "s3:DeleteObjectTagging",
        "s3:RestoreObject",
      ]
      resources = ["${each.value.arn}/staging/*"]
      principals {
        type        = "*"
        identifiers = ["*"]
      }
      condition {
        test     = "ArnNotEquals"
        variable = "aws:PrincipalArn"
        values   = [var.staging_writer_role_arn]
      }
    }
  }

  # Deleting a staged file cannot hide a swap: the verdict re-hash then
  # fails and the model is rejected. Deletes are allowed for intake and for
  # the deployer (teardown, terraform destroy) only.
  dynamic "statement" {
    for_each = each.key == "quarantine" ? [1] : []
    content {
      sid       = "StagingDeletableByIntakeOrTeardownOnly"
      effect    = "Deny"
      actions   = ["s3:DeleteObject", "s3:DeleteObjectVersion"]
      resources = ["${each.value.arn}/staging/*"]
      principals {
        type        = "*"
        identifiers = ["*"]
      }
      condition {
        test     = "ArnNotLike"
        variable = "aws:PrincipalArn"
        values   = [var.staging_writer_role_arn, var.staging_deleter_arn_pattern]
      }
    }
  }
}

resource "aws_s3_bucket_policy" "this" {
  for_each = aws_s3_bucket.this
  bucket   = each.value.id
  policy   = data.aws_iam_policy_document.bucket[each.key].json

  depends_on = [aws_s3_bucket_public_access_block.this]
}
