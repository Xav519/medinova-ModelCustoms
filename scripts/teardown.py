"""Delete the project's hourly-billed SageMaker resources and ECR images (hard rule 6).

Scope is the ``model-customs-`` prefix only: resources of anyone else in the
account are reported by ``cost_check.py`` but never touched here. The interface
VPC endpoints are removed by Terraform (``make test-network-down``), which
``make teardown`` runs after this script.

Use ``--dry-run`` to see what would be deleted.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

import boto3

PREFIX = "model-customs-"


def _ours(name: str) -> bool:
    return name.startswith(PREFIX)


def teardown_sagemaker(sm: Any, dry_run: bool) -> list[str]:
    actions: list[str] = []
    for page in sm.get_paginator("list_endpoints").paginate():
        for ep in page["Endpoints"]:
            name = ep["EndpointName"]
            if not _ours(name):
                continue
            config = sm.describe_endpoint(EndpointName=name).get("EndpointConfigName")
            actions.append(f"delete endpoint {name}")
            if not dry_run:
                sm.delete_endpoint(EndpointName=name)
            if config and _ours(config):
                actions.append(f"delete endpoint config {config}")
                if not dry_run:
                    sm.delete_endpoint_config(EndpointConfigName=config)

    for page in sm.get_paginator("list_training_jobs").paginate(StatusEquals="InProgress"):
        for job in page["TrainingJobSummaries"]:
            name = job["TrainingJobName"]
            if _ours(name):
                actions.append(f"stop training job {name}")
                if not dry_run:
                    sm.stop_training_job(TrainingJobName=name)
    return actions


def teardown_ecr(ecr: Any, dry_run: bool) -> list[str]:
    actions: list[str] = []
    for page in ecr.get_paginator("describe_repositories").paginate():
        for repo in page["repositories"]:
            name = repo["repositoryName"]
            if not _ours(name):
                continue
            ids = [
                image_id
                for img_page in ecr.get_paginator("list_images").paginate(repositoryName=name)
                for image_id in img_page["imageIds"]
            ]
            # BatchDeleteImage accepts at most 100 image IDs per call.
            for start in range(0, len(ids), 100):
                chunk = ids[start : start + 100]
                actions.append(f"delete {len(chunk)} image(s) from {name}")
                if not dry_run:
                    ecr.batch_delete_image(repositoryName=name, imageIds=chunk)
    return actions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--profile", default="model-customs")
    parser.add_argument("--region", default="us-east-1")
    args = parser.parse_args(argv)

    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    actions = [
        *teardown_sagemaker(session.client("sagemaker"), args.dry_run),
        *teardown_ecr(session.client("ecr"), args.dry_run),
    ]
    prefix = "[dry run] " if args.dry_run else ""
    for action in actions:
        print(f"{prefix}{action}")
    if not actions:
        print("Nothing to tear down.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
