from typing import Any

import boto3
import pytest


@pytest.fixture
def aws_client():
    """Offline boto3 client for botocore Stubber tests. Dummy credentials, no AWS call."""

    def make(service: str) -> Any:
        return boto3.client(
            service,
            region_name="us-east-1",
            aws_access_key_id="testing",
            aws_secret_access_key="testing",
        )

    return make
