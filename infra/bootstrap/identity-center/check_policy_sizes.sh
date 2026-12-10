#!/usr/bin/env bash
# Render every policy document in policies.tf OFFLINE (dummy credentials, no
# AWS calls, no resources) and check it against its AWS size quota.
# IAM counts characters excluding whitespace:
#   - permission set inline policy: 10,240   (IAM Identity Center quota)
#   - customer managed policy:       6,144   (IAM quota; also the boundary)
# Fails if any document is over its limit; warns above WARN_PCT (default 90%).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
WARN_PCT="${WARN_PCT:-90}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

cp "$HERE/policies.tf" "$HERE/variables.tf" "$WORK/"
cat > "$WORK/main.tf" <<'TF'
terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = "= 6.74.0" }
  }
}
provider "aws" {
  region                      = "us-east-1"
  access_key                  = "offline"
  secret_key                  = "offline"
  skip_credentials_validation = true
  skip_requesting_account_id  = true
  skip_metadata_api_check     = true
}
locals {
  boundary_policy_arn = "arn:aws:iam::${var.target_account_id}:policy/ModelCustomsBoundary"
  deployer_managed_policy_arns = [
    "arn:aws:iam::${var.target_account_id}:policy/ModelCustomsDeployerPlatform",
    "arn:aws:iam::${var.target_account_id}:policy/ModelCustomsDeployerMlops",
  ]
}
output "deployer" { value = data.aws_iam_policy_document.deployer.minified_json }
output "deployer_platform" { value = data.aws_iam_policy_document.deployer_platform.minified_json }
output "deployer_mlops" { value = data.aws_iam_policy_document.deployer_mlops.minified_json }
output "boundary" { value = data.aws_iam_policy_document.boundary.minified_json }
TF
# A 12-digit placeholder account ID gives the same length as a real one.
cat > "$WORK/terraform.tfvars" <<'TF'
sso_admin_profile         = "offline"
target_profile            = "offline"
target_account_id         = "123456789012"
identity_center_user_name = "offline"
TF

cd "$WORK"
terraform init -input=false -backend=false >/dev/null
terraform apply -auto-approve -input=false -lock=false >/dev/null

status=0
printf '%-20s %8s %8s %6s\n' document chars limit used
for doc in deployer:10240 deployer_platform:6144 deployer_mlops:6144 boundary:6144; do
  name="${doc%%:*}"; limit="${doc##*:}"
  size="$(terraform output -raw "$name" | tr -d ' \t\r\n' | wc -c)"
  pct=$(( size * 100 / limit ))
  flag=""
  if (( size > limit )); then flag="OVER LIMIT"; status=1
  elif (( pct >= WARN_PCT )); then flag="WARNING: above ${WARN_PCT}%, little headroom"; fi
  printf '%-20s %8d %8d %5d%% %s\n' "$name" "$size" "$limit" "$pct" "$flag"
done
exit "$status"
