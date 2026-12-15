from botocore.stub import Stubber

from scripts import teardown


def _endpoint(name: str) -> dict:
    return {
        "EndpointName": name,
        "EndpointArn": f"arn:aws:sagemaker:us-east-1:111111111111:endpoint/{name}",
        "CreationTime": "2026-12-14T00:00:00Z",
        "LastModifiedTime": "2026-12-14T00:00:00Z",
        "EndpointStatus": "InService",
    }


def test_only_project_endpoints_are_deleted(aws_client):
    sm = aws_client("sagemaker")
    with Stubber(sm) as stub:
        stub.add_response(
            "list_endpoints",
            {"Endpoints": [_endpoint("other-team"), _endpoint("model-customs-r1")]},
        )
        stub.add_response(
            "describe_endpoint",
            {
                "EndpointName": "model-customs-r1",
                "EndpointArn": "arn:aws:sagemaker:us-east-1:111111111111:endpoint/model-customs-r1",
                "EndpointConfigName": "model-customs-r1-config",
                "EndpointStatus": "InService",
                "CreationTime": "2026-12-14T00:00:00Z",
                "LastModifiedTime": "2026-12-14T00:00:00Z",
            },
            {"EndpointName": "model-customs-r1"},
        )
        stub.add_response("delete_endpoint", {}, {"EndpointName": "model-customs-r1"})
        stub.add_response(
            "delete_endpoint_config", {}, {"EndpointConfigName": "model-customs-r1-config"}
        )
        stub.add_response("list_training_jobs", {"TrainingJobSummaries": []})
        actions = teardown.teardown_sagemaker(sm, dry_run=False)
        stub.assert_no_pending_responses()
    assert actions == [
        "delete endpoint model-customs-r1",
        "delete endpoint config model-customs-r1-config",
    ]


def test_dry_run_deletes_nothing(aws_client):
    sm = aws_client("sagemaker")
    with Stubber(sm) as stub:
        stub.add_response("list_endpoints", {"Endpoints": [_endpoint("model-customs-r1")]})
        stub.add_response(
            "describe_endpoint",
            {
                "EndpointName": "model-customs-r1",
                "EndpointArn": "arn:aws:sagemaker:us-east-1:111111111111:endpoint/model-customs-r1",
                "EndpointConfigName": "model-customs-r1-config",
                "EndpointStatus": "InService",
                "CreationTime": "2026-12-14T00:00:00Z",
                "LastModifiedTime": "2026-12-14T00:00:00Z",
            },
        )
        stub.add_response("list_training_jobs", {"TrainingJobSummaries": []})
        # No delete_* responses are queued: any delete call would raise.
        actions = teardown.teardown_sagemaker(sm, dry_run=True)
    assert len(actions) == 2


def test_ecr_images_deleted_in_batches_of_100(aws_client):
    ecr = aws_client("ecr")
    ids = [{"imageDigest": f"sha256:{i:064x}"} for i in range(150)]
    with Stubber(ecr) as stub:
        stub.add_response(
            "describe_repositories", {"repositories": [{"repositoryName": "model-customs-serving"}]}
        )
        stub.add_response("list_images", {"imageIds": ids})
        stub.add_response("batch_delete_image", {"imageIds": ids[:100]})
        stub.add_response("batch_delete_image", {"imageIds": ids[100:]})
        actions = teardown.teardown_ecr(ecr, dry_run=False)
        stub.assert_no_pending_responses()
    assert actions == [
        "delete 100 image(s) from model-customs-serving",
        "delete 50 image(s) from model-customs-serving",
    ]
