"""List AWS resources that still cost money (hard rule 6).

Two kinds of cost are reported:

* ``hourly``: resources billed while they exist and that must be gone after
  every run or test session (SageMaker endpoints, running training jobs,
  interface VPC endpoints, NAT gateways, Elastic IPs). Any of them makes the
  command exit with status 1.
* ``standing``: small storage-type costs the project accepts between sessions
  (the KMS key, ECR images). They are listed for awareness; ``make teardown``
  removes the ECR images.

Read-only: the script only calls List/Describe APIs.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from typing import Any

import boto3

PREFIX = "model-customs"


@dataclass(frozen=True)
class Finding:
    kind: str  # "hourly" or "standing"
    service: str
    resource: str
    detail: str


def sagemaker_endpoints(sm: Any) -> list[Finding]:
    """Every endpoint in the Region, whatever its name: each one is billed."""
    findings = []
    for page in sm.get_paginator("list_endpoints").paginate():
        for ep in page["Endpoints"]:
            findings.append(
                Finding("hourly", "sagemaker", ep["EndpointName"], f"status={ep['EndpointStatus']}")
            )
    return findings


def sagemaker_training_jobs(sm: Any) -> list[Finding]:
    findings = []
    paginator = sm.get_paginator("list_training_jobs")
    for page in paginator.paginate(StatusEquals="InProgress"):
        for job in page["TrainingJobSummaries"]:
            findings.append(
                Finding("hourly", "sagemaker", job["TrainingJobName"], "training job in progress")
            )
    return findings


def vpc_endpoints(ec2: Any) -> list[Finding]:
    """Interface and Gateway Load Balancer endpoints are billed hourly; S3 gateway ones are free."""
    findings = []
    states = ["pendingAcceptance", "pending", "available"]
    filters = [{"Name": "vpc-endpoint-state", "Values": states}]
    for page in ec2.get_paginator("describe_vpc_endpoints").paginate(Filters=filters):
        for ep in page["VpcEndpoints"]:
            if ep["VpcEndpointType"] == "Gateway":
                continue
            detail = f"{ep['VpcEndpointType']} {ep['ServiceName']}"
            findings.append(Finding("hourly", "ec2", ep["VpcEndpointId"], detail))
    return findings


def nat_gateways(ec2: Any) -> list[Finding]:
    """Hard rule 10: there must never be one."""
    findings = []
    filters = [{"Name": "state", "Values": ["pending", "available"]}]
    for page in ec2.get_paginator("describe_nat_gateways").paginate(Filter=filters):
        for nat in page["NatGateways"]:
            nat_id = nat["NatGatewayId"]
            findings.append(Finding("hourly", "ec2", nat_id, "NAT gateway (forbidden)"))
    return findings


def elastic_ips(ec2: Any) -> list[Finding]:
    """Public IPv4 addresses are billed hourly, attached or not."""
    return [
        Finding("hourly", "ec2", addr.get("AllocationId", addr["PublicIp"]), addr["PublicIp"])
        for addr in ec2.describe_addresses()["Addresses"]
    ]


def ecr_images(ecr: Any) -> list[Finding]:
    findings = []
    for page in ecr.get_paginator("describe_repositories").paginate():
        for repo in page["repositories"]:
            name = repo["repositoryName"]
            if not name.startswith(f"{PREFIX}-"):
                continue
            count, size = 0, 0
            for img_page in ecr.get_paginator("describe_images").paginate(repositoryName=name):
                for img in img_page["imageDetails"]:
                    count += 1
                    size += img.get("imageSizeInBytes", 0)
            if count:
                findings.append(
                    Finding("standing", "ecr", name, f"{count} image(s), {size / 1024**3:.2f} GiB")
                )
    return findings


def kms_keys(kms: Any) -> list[Finding]:
    findings = []
    for page in kms.get_paginator("list_aliases").paginate():
        for alias in page["Aliases"]:
            if alias["AliasName"].startswith(f"alias/{PREFIX}") and "TargetKeyId" in alias:
                meta = kms.describe_key(KeyId=alias["TargetKeyId"])["KeyMetadata"]
                findings.append(
                    Finding("standing", "kms", alias["AliasName"], f"state={meta['KeyState']}")
                )
    return findings


def collect(session: Any) -> list[Finding]:
    sm = session.client("sagemaker")
    ec2 = session.client("ec2")
    return [
        *sagemaker_endpoints(sm),
        *sagemaker_training_jobs(sm),
        *vpc_endpoints(ec2),
        *nat_gateways(ec2),
        *elastic_ips(ec2),
        *ecr_images(session.client("ecr")),
        *kms_keys(session.client("kms")),
    ]


def render(findings: list[Finding]) -> str:
    if not findings:
        return "No billable resources found."
    lines = [f"{'KIND':<9} {'SERVICE':<10} {'RESOURCE':<45} DETAIL"]
    for f in sorted(findings, key=lambda f: (f.kind, f.service, f.resource)):
        lines.append(f"{f.kind:<9} {f.service:<10} {f.resource:<45} {f.detail}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--profile", default="model-customs")
    parser.add_argument("--region", default="us-east-1")
    args = parser.parse_args(argv)

    findings = collect(boto3.Session(profile_name=args.profile, region_name=args.region))
    print(render(findings))
    hourly = [f for f in findings if f.kind == "hourly"]
    if hourly:
        message = f"\n{len(hourly)} resource(s) billed by the hour. Run `make teardown`."
        print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
