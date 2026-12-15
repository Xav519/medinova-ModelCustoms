"""Offline regression tests for the bucket policy logic (Phase 1 bug and cases 1-3).

The policy below mirrors the statements in infra/terraform/modules/storage/main.tf.
The live tests (tests/live) run the same evaluator on the policy actually deployed.
"""

from tests.policy_eval import denying_statements

BUCKET = "arn:aws:s3:::model-customs-quarantine-111111111111"
KEY = "arn:aws:kms:us-east-1:111111111111:key/00000000-0000-0000-0000-000000000000"
INTAKE = "arn:aws:iam::111111111111:role/model-customs-intake"
DEPLOYER = (
    "arn:aws:iam::111111111111:role/aws-reserved/sso.amazonaws.com/"
    "AWSReservedSSO_ModelCustomsDeployer_abc123"
)
SSE = "s3:x-amz-server-side-encryption"
SSE_KEY = "s3:x-amz-server-side-encryption-aws-kms-key-id"


def _policy(sse_operator: str = "StringNotEquals", with_null: bool = True) -> dict:
    def encryption_deny(sid: str, key: str, value: str) -> dict:
        condition = {sse_operator: {key: value}}
        if with_null:
            condition["Null"] = {key: "false"}
        return {
            "Sid": sid,
            "Effect": "Deny",
            "Action": "s3:PutObject",
            "Resource": f"{BUCKET}/*",
            "Condition": condition,
        }

    return {
        "Statement": [
            {
                "Sid": "DenyInsecureTransport",
                "Effect": "Deny",
                "Action": "s3:*",
                "Resource": [BUCKET, f"{BUCKET}/*"],
                "Condition": {"Bool": {"aws:SecureTransport": "false"}},
            },
            encryption_deny("DenyNonKmsEncryption", SSE, "aws:kms"),
            encryption_deny("DenyOtherKmsKeys", SSE_KEY, KEY),
            {
                "Sid": "StagingWritableByIntakeOnly",
                "Effect": "Deny",
                "Action": ["s3:PutObject", "s3:PutObjectTagging"],
                "Resource": f"{BUCKET}/staging/*",
                "Condition": {"ArnNotEquals": {"aws:PrincipalArn": INTAKE}},
            },
        ]
    }


def _ctx(**extra: str) -> dict:
    return {"aws:SecureTransport": "true", "aws:PrincipalArn": DEPLOYER, **extra}


def test_case1_upload_without_encryption_header_is_allowed():
    assert denying_statements(_policy(), "s3:PutObject", f"{BUCKET}/incoming/a", _ctx()) == []


def test_case1_explicit_project_key_is_allowed():
    ctx = _ctx(**{SSE: "aws:kms", SSE_KEY: KEY})
    assert denying_statements(_policy(), "s3:PutObject", f"{BUCKET}/incoming/a", ctx) == []


def test_case2_sse_s3_is_denied():
    ctx = _ctx(**{SSE: "AES256"})
    denied = denying_statements(_policy(), "s3:PutObject", f"{BUCKET}/incoming/a", ctx)
    assert denied == ["DenyNonKmsEncryption"]


def test_case2_other_kms_key_is_denied():
    other = "arn:aws:kms:us-east-1:111111111111:alias/aws/s3"
    ctx = _ctx(**{SSE: "aws:kms", SSE_KEY: other})
    denied = denying_statements(_policy(), "s3:PutObject", f"{BUCKET}/incoming/a", ctx)
    assert denied == ["DenyOtherKmsKeys"]


def test_case3_plain_http_is_denied_for_reads_and_writes():
    ctx = _ctx(**{"aws:SecureTransport": "false"})
    for action in ("s3:GetObject", "s3:PutObject", "s3:ListBucket"):
        resource = BUCKET if action == "s3:ListBucket" else f"{BUCKET}/incoming/a"
        assert "DenyInsecureTransport" in denying_statements(_policy(), action, resource, ctx)


def test_staging_is_writable_by_intake_only():
    resource = f"{BUCKET}/staging/run-1/model.safetensors"
    assert denying_statements(_policy(), "s3:PutObject", resource, _ctx()) == [
        "StagingWritableByIntakeOnly"
    ]
    intake_ctx = _ctx(**{"aws:PrincipalArn": INTAKE})
    assert denying_statements(_policy(), "s3:PutObject", resource, intake_ctx) == []


def test_regression_ifexists_in_a_deny_blocks_uploads_without_headers():
    """The Phase 1 bug: StringNotEqualsIfExists without a Null guard denies plain uploads."""
    buggy = _policy(sse_operator="StringNotEqualsIfExists", with_null=False)
    denied = denying_statements(buggy, "s3:PutObject", f"{BUCKET}/incoming/a", _ctx())
    assert denied == ["DenyNonKmsEncryption", "DenyOtherKmsKeys"]
