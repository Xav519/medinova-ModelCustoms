from botocore.stub import Stubber

from scripts import quota_check


def _quota(name: str, value: float) -> dict:
    return {"QuotaName": name, "QuotaCode": "L-TEST", "Value": value, "ServiceCode": "sagemaker"}


def test_backend_defaults_match_decision_d12():
    assert quota_check.BACKEND_INSTANCE_TYPES == {"cpu": "ml.c7i.2xlarge", "gpu": "ml.g5.xlarge"}


def test_find_endpoint_quota_matches_exact_name(aws_client):
    sq = aws_client("service-quotas")
    with Stubber(sq) as stub:
        stub.add_response(
            "list_service_quotas",
            {
                "Quotas": [
                    _quota("ml.c7i.2xlarge for training job usage", 0),
                    _quota("ml.c7i.2xlarge for endpoint usage", 16),
                ]
            },
            {"ServiceCode": "sagemaker"},
        )
        quota = quota_check.find_endpoint_quota(sq, "ml.c7i.2xlarge")
    assert quota is not None
    assert quota["Value"] == 16
