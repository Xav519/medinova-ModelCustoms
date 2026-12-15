"""Check the SageMaker endpoint quota for the serving instance type (hard rule 19, D-12).

Read-only. Exits 1 when the applied quota is below the number of endpoints a
gate run needs (one at a time), so the pipeline is never started against a
quota that would fail at CreateEndpoint.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

import boto3

BACKEND_INSTANCE_TYPES = {"cpu": "ml.c7i.2xlarge", "gpu": "ml.g5.xlarge"}


def find_endpoint_quota(sq: Any, instance_type: str) -> dict[str, Any] | None:
    wanted = f"{instance_type} for endpoint usage"
    for page in sq.get_paginator("list_service_quotas").paginate(ServiceCode="sagemaker"):
        for quota in page["Quotas"]:
            if quota["QuotaName"] == wanted:
                return quota
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backend", choices=sorted(BACKEND_INSTANCE_TYPES), default="cpu")
    parser.add_argument("--instance-type", help="Overrides the backend default.")
    parser.add_argument("--required", type=int, default=1)
    parser.add_argument("--profile", default="model-customs")
    parser.add_argument("--region", default="us-east-1")
    args = parser.parse_args(argv)

    instance_type = args.instance_type or BACKEND_INSTANCE_TYPES[args.backend]
    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    quota = find_endpoint_quota(session.client("service-quotas"), instance_type)
    if quota is None:
        print(f"No quota named '{instance_type} for endpoint usage' found.", file=sys.stderr)
        return 2

    value = int(quota["Value"])
    print(f"{quota['QuotaCode']}  {quota['QuotaName']}: {value} (need {args.required})")
    if value < args.required:
        print("Quota too low: request an increase before deploying.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
