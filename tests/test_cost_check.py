from botocore.stub import Stubber

from scripts import cost_check

ARN = "arn:aws:sagemaker:us-east-1:111111111111:endpoint/model-customs-run-1"


def test_endpoints_are_hourly_findings(aws_client):
    sm = aws_client("sagemaker")
    with Stubber(sm) as stub:
        stub.add_response(
            "list_endpoints",
            {
                "Endpoints": [
                    {
                        "EndpointName": "model-customs-run-1",
                        "EndpointArn": ARN,
                        "CreationTime": "2026-12-14T00:00:00Z",
                        "LastModifiedTime": "2026-12-14T00:00:00Z",
                        "EndpointStatus": "InService",
                    }
                ]
            },
        )
        findings = cost_check.sagemaker_endpoints(sm)
    assert findings == [
        cost_check.Finding("hourly", "sagemaker", "model-customs-run-1", "status=InService")
    ]


def test_gateway_endpoints_are_free_interface_endpoints_are_not(aws_client):
    ec2 = aws_client("ec2")
    with Stubber(ec2) as stub:
        stub.add_response(
            "describe_vpc_endpoints",
            {
                "VpcEndpoints": [
                    {
                        "VpcEndpointId": "vpce-gw",
                        "VpcEndpointType": "Gateway",
                        "ServiceName": "com.amazonaws.us-east-1.s3",
                    },
                    {
                        "VpcEndpointId": "vpce-if",
                        "VpcEndpointType": "Interface",
                        "ServiceName": "com.amazonaws.us-east-1.ecr.api",
                    },
                ]
            },
        )
        findings = cost_check.vpc_endpoints(ec2)
    assert [f.resource for f in findings] == ["vpce-if"]
    assert findings[0].kind == "hourly"


def test_nat_gateway_is_flagged(aws_client):
    ec2 = aws_client("ec2")
    with Stubber(ec2) as stub:
        stub.add_response("describe_nat_gateways", {"NatGateways": [{"NatGatewayId": "nat-1"}]})
        findings = cost_check.nat_gateways(ec2)
    assert findings[0].resource == "nat-1"
    assert findings[0].kind == "hourly"


def test_ecr_ignores_other_repositories_and_sums_sizes(aws_client):
    ecr = aws_client("ecr")
    with Stubber(ecr) as stub:
        stub.add_response(
            "describe_repositories",
            {
                "repositories": [
                    {"repositoryName": "someone-else"},
                    {"repositoryName": "model-customs-serving"},
                ]
            },
        )
        stub.add_response(
            "describe_images",
            {
                "imageDetails": [
                    {"imageSizeInBytes": 1024**3},
                    {"imageSizeInBytes": 1024**3},
                ]
            },
            {"repositoryName": "model-customs-serving"},
        )
        findings = cost_check.ecr_images(ecr)
    assert findings == [
        cost_check.Finding("standing", "ecr", "model-customs-serving", "2 image(s), 2.00 GiB")
    ]


def test_render_empty():
    assert cost_check.render([]) == "No billable resources found."


def test_main_exit_code_depends_on_hourly(monkeypatch):
    monkeypatch.setattr(cost_check.boto3, "Session", lambda **_: object())
    monkeypatch.setattr(
        cost_check, "collect", lambda _s: [cost_check.Finding("standing", "kms", "k", "")]
    )
    assert cost_check.main([]) == 0
    monkeypatch.setattr(
        cost_check, "collect", lambda _s: [cost_check.Finding("hourly", "ec2", "vpce", "")]
    )
    assert cost_check.main([]) == 1
