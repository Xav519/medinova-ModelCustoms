"""Static guards on the Terraform code for hard rules 10 and 11.

They complement the SCP and the deployer policy (D-8): a forbidden resource
is caught at review time, before any plan is run.
"""

import re
from pathlib import Path

TF_ROOT = Path(__file__).resolve().parent.parent / "infra" / "terraform"
TF_FILES = sorted(TF_ROOT.rglob("*.tf"))

FORBIDDEN_RESOURCES = [
    "aws_nat_gateway",
    "aws_internet_gateway",
    "aws_egress_only_internet_gateway",
    "aws_eip",
]


def _code(path: Path) -> str:
    # Drop comments so that explanations mentioning NAT do not count.
    return "\n".join(line.split("#", 1)[0] for line in path.read_text().splitlines())


def test_terraform_files_exist():
    assert TF_FILES, "no Terraform files found"


def test_no_internet_path_resources():
    for path in TF_FILES:
        code = _code(path)
        for resource in FORBIDDEN_RESOURCES:
            assert not re.search(rf'resource\s+"{resource}"', code), f"{resource} in {path}"


def test_no_default_route_to_internet():
    for path in TF_FILES:
        assert "0.0.0.0/0" not in _code(path), f"default route or open CIDR in {path}"


def test_subnets_never_assign_public_ips():
    for path in TF_FILES:
        assert "map_public_ip_on_launch = true" not in _code(path), path


def test_interface_endpoints_are_behind_the_test_network_toggle():
    network = _code(TF_ROOT / "modules" / "network" / "main.tf")
    block = network.split('resource "aws_vpc_endpoint" "interface"', 1)[1]
    assert "var.enable_test_network ?" in block.split("}", 1)[0]


def test_every_role_gets_the_permissions_boundary():
    role_module = _code(TF_ROOT / "modules" / "iam" / "component_role" / "main.tf")
    assert "permissions_boundary = var.boundary_policy_arn" in role_module
    for path in TF_FILES:
        if path.parent.name == "component_role":
            continue
        assert not re.search(r'resource\s+"aws_iam_role"\s', _code(path)), (
            f"{path}: create roles through modules/iam/component_role"
        )


def test_test_network_defaults_off():
    variables = (TF_ROOT / "envs" / "dev" / "variables.tf").read_text()
    block = variables.split('variable "enable_test_network"', 1)[1].split("}", 1)[0]
    assert "default     = false" in block


def test_encryption_denies_do_not_block_uploads_without_headers():
    """Regression: a Deny with StringNotEqualsIfExists matches requests that send
    no SSE header, which blocked every normal upload (found in the Phase 1 apply)."""
    storage = _code(TF_ROOT / "modules" / "storage" / "main.tf")
    assert "StringNotEqualsIfExists" not in storage
    for sid in ("DenyNonKmsEncryption", "DenyOtherKmsKeys"):
        block = storage.split(f'sid       = "{sid}"', 1)[1].split("statement {", 1)[0]
        assert 'test     = "Null"' in block, sid
