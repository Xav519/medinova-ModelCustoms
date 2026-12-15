"""Live checks of the deployed quarantine bucket (cases 1-3 of the Phase 1 review).

Skipped unless pytest runs with --live (`make test-live`). They need a valid
`model-customs` SSO session and the main stack applied. They write two tiny
probe objects under incoming/live-probe/ and delete every version afterwards.
Plain HTTP is NOT tried for real: the request would carry the session token in
cleartext. Case 3 evaluates the deployed policy instead.
"""

import json
import subprocess
import uuid
from pathlib import Path

import boto3
import pytest
from botocore.exceptions import ClientError

from tests.policy_eval import denying_statements

pytestmark = pytest.mark.live

TF_DIR = Path(__file__).resolve().parents[2] / "infra" / "terraform" / "envs" / "dev"
PREFIX = "incoming/live-probe/"


@pytest.fixture(scope="module")
def stack() -> dict:
    out = subprocess.run(  # noqa: S603 - fixed argv, no user input
        ["terraform", f"-chdir={TF_DIR}", "output", "-json"],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    )
    outputs = {k: v["value"] for k, v in json.loads(out.stdout).items()}
    if not outputs:
        pytest.skip("main stack not applied")
    return outputs


@pytest.fixture(scope="module")
def s3():
    return boto3.Session(profile_name="model-customs", region_name="us-east-1").client("s3")


@pytest.fixture(scope="module")
def bucket(stack, s3):
    name = stack["bucket_names"]["quarantine"]
    yield name
    versions = s3.list_object_versions(Bucket=name, Prefix=PREFIX)
    for item in versions.get("Versions", []) + versions.get("DeleteMarkers", []):
        s3.delete_object(Bucket=name, Key=item["Key"], VersionId=item["VersionId"])


def _key() -> str:
    return f"{PREFIX}{uuid.uuid4().hex}.txt"


def _denied_by_bucket_policy(call) -> bool:
    with pytest.raises(ClientError) as err:
        call()
    message = str(err.value)
    return "AccessDenied" in message and "resource-based policy" in message


def test_case1_plain_upload_is_encrypted_with_project_key(stack, s3, bucket):
    key = _key()
    s3.put_object(Bucket=bucket, Key=key, Body=b"probe")
    head = s3.head_object(Bucket=bucket, Key=key)
    assert head["ServerSideEncryption"] == "aws:kms"
    assert head["SSEKMSKeyId"] == stack["data_key_arn"]
    assert head["BucketKeyEnabled"] is True


def test_case2_sse_s3_is_denied(s3, bucket):
    assert _denied_by_bucket_policy(
        lambda: s3.put_object(Bucket=bucket, Key=_key(), Body=b"x", ServerSideEncryption="AES256")
    )


def test_case2_other_kms_key_is_denied(s3, bucket):
    account = boto3.Session(profile_name="model-customs").client("sts").get_caller_identity()
    other = f"arn:aws:kms:us-east-1:{account['Account']}:alias/aws/s3"
    assert _denied_by_bucket_policy(
        lambda: s3.put_object(
            Bucket=bucket, Key=_key(), Body=b"x", ServerSideEncryption="aws:kms", SSEKMSKeyId=other
        )
    )


def test_staging_write_is_denied_for_the_deployer(s3, bucket):
    assert _denied_by_bucket_policy(
        lambda: s3.put_object(Bucket=bucket, Key="staging/live-probe/x.txt", Body=b"x")
    )


def test_case3_deployed_policy_denies_plain_http(s3, bucket):
    policy = json.loads(s3.get_bucket_policy(Bucket=bucket)["Policy"])
    ctx = {"aws:SecureTransport": "false", "aws:PrincipalArn": "arn:aws:iam::0:role/any"}
    for action, resource in [
        ("s3:GetObject", f"arn:aws:s3:::{bucket}/incoming/a"),
        ("s3:PutObject", f"arn:aws:s3:::{bucket}/incoming/a"),
        ("s3:ListBucket", f"arn:aws:s3:::{bucket}"),
    ]:
        assert "DenyInsecureTransport" in denying_statements(policy, action, resource, ctx)
    # And the same request over TLS without headers is not denied (the Phase 1 bug).
    ctx["aws:SecureTransport"] = "true"
    assert (
        denying_statements(policy, "s3:PutObject", f"arn:aws:s3:::{bucket}/incoming/a", ctx) == []
    )
