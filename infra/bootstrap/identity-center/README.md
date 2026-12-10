# Bootstrap: IAM Identity Center access for Model Customs

This one-time bootstrap gives the human operator **short-lived, least-privilege** credentials for the project. No IAM user, no long-lived access keys.

## What it creates

| Resource | Where | Purpose |
|---|---|---|
| `ModelCustomsBoundary` (IAM managed policy) | Workload account | Permissions boundary that every project role must carry. It caps what any workload role can ever do. |
| `ModelCustomsDeployer` (permission set, 4h sessions) | Identity Center | What the operator can do: manage only `model-customs-*` resources. Carries the inline policy (IAM, KMS, all explicit Deny guardrails). |
| `ModelCustomsDeployerPlatform`, `ModelCustomsDeployerMlops` (IAM managed policies) | Workload account | The rest of the deployer rights, attached to the permission set by name. Split out because of policy size limits (see below). |
| Account assignment | Identity Center | Gives your Identity Center user that permission set on the workload account. |

All of these are free. IAM, IAM Identity Center and permission sets have no charge.

## Guardrails built into the deployer policy

- **Name scoping:** S3, IAM, ECR, Lambda, Step Functions, EventBridge, CodeBuild, SageMaker, logs, budgets, secrets and parameters are limited to the `model-customs` prefix.
- **No privilege escalation:** roles can only be created with `ModelCustomsBoundary` attached. The deployer cannot edit or remove the boundary.
- **No internet path:** explicit Deny on NAT gateways, internet gateways, egress-only gateways and Elastic IPs (hard rule 10).
- **Cost guardrail:** SageMaker endpoints and training jobs can only use the instance types in `allowed_sagemaker_instance_types` (default `ml.g5.xlarge`).
- **Narrow Security Hub rights:** only the hub itself and the account's `default` product (custom findings).

Every `Resource = "*"` in `policies.tf` has a comment explaining why AWS requires it.

## Policy size limits

AWS caps policy size (whitespace is not counted): 10,240 characters for a permission set inline policy, 6,144 for a customer managed policy. A permissions boundary is a single managed policy and cannot be split. Run the offline checker after any change to `policies.tf` (no AWS credentials needed, nothing is created):

```bash
./check_policy_sizes.sh
```

It fails if a document is over its limit and warns above 90%. The boundary has the least headroom, so keep it to what workload roles actually need.

## Steps

1. Sign in with your existing admin profile, used for this bootstrap only:
   ```bash
   aws sso login --profile <admin-profile>
   ```
2. Fill in the variables:
   ```bash
   cp terraform.tfvars.example terraform.tfvars
   ```
3. Review the plan, then apply:
   ```bash
   terraform init
   terraform plan -out tfplan
   terraform apply tfplan
   ```
4. Configure the project profile:
   ```bash
   aws configure sso --profile model-customs
   ```
   Pick the `ModelCustomsDeployer` role and region `us-east-1`.
5. Check it works:
   ```bash
   aws sts get-caller-identity --profile model-customs
   ```
   From now on, the Makefile uses `AWS_PROFILE=model-customs`.

## Notes

- Terraform state for this bootstrap is local and gitignored. Keep it, or re-import the resources if you lose it.
- The first `terraform apply` of the main stack may hit a few `AccessDenied` errors. Terraform calls many read APIs that are only discovered at runtime. When that happens, add the specific action here; never widen to `service:*`.
