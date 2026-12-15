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


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--live", action="store_true", help="run tests against the real AWS account")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--live"):
        return
    skip = pytest.mark.skip(reason="live AWS test: run with --live (make test-live)")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)
