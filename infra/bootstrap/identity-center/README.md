# Bootstrap: accounts, guardrails and operator access for Model Customs

This one-time bootstrap gives the human operator **short-lived, least-privilege** credentials for the project and fences in the workload account. No IAM user, no long-lived access keys.

## Account layout

| Account | Role in the project |
|---|---|
| Management account | AWS Organizations, IAM Identity Center, organization trail and its log bucket. **No workload runs here** (SCPs do not apply to the management account). |
| Workload (member) account | Everything Model Customs deploys. Created with `aws organizations create-account`; it has **no root user credentials** (centralized root access). |

## What it creates

| Resource | Where | Purpose |
|---|---|---|
| `ModelCustomsBoundary` (IAM managed policy) | Workload account | Permissions boundary that every project role must carry. It caps what any workload role can ever do. |
| `ModelCustomsDeployer` (permission set, 4h sessions) | Identity Center | What the operator can do: manage only `model-customs-*` resources. Carries the inline policy (IAM, KMS, all explicit Deny guardrails). |
| `ModelCustomsDeployerPlatform`, `ModelCustomsDeployerMlops` (IAM managed policies) | Workload account | The rest of the deployer rights, attached to the permission set by name. Split out because of policy size limits (see below). |
| Account assignment | Identity Center | Gives your Identity Center user that permission set on the workload account. |
| `model-customs-member-guardrails` (SCP) | Organizations, attached to the workload account | Region lock (global services and Bedrock US cross-Region inference profiles still work), no leaving the organization, no CloudTrail tampering, no NAT gateways, no IAM users or access keys. `OrganizationAccountAccessRole` is the break-glass exception for the region and CloudTrail statements. Source: `scp/`. |
| Centralized root access | Organizations + IAM | `RootCredentialsManagement` and `RootSessions`: member accounts have no root password and cannot recover one; root-only tasks run as scoped privileged actions from the management account. |
| `model-customs-org-trail` (organization trail) | Management account | Management events from all accounts and Regions, log file validation on. Members cannot modify it. |
| `model-customs-org-trail-222222222222` (S3, suffix = management account ID) | Management account | Trail logs: private, versioned, TLS only, SSE-S3, expire after `org_trail_retention_days` (365). SSE-S3 instead of a CMK saves about $1/month against the $40 budget. |

Cost: S3 storage for trail logs (cents). Everything else is free (the first copy of management events in CloudTrail has no charge).

## Guardrails built into the deployer policy

- **Name scoping:** S3, IAM, ECR, Lambda, Step Functions, EventBridge, CodeBuild, SageMaker, logs, budgets, secrets and parameters are limited to the `model-customs` prefix.
- **No privilege escalation:** roles can only be created with `ModelCustomsBoundary` attached. The deployer cannot edit or remove the boundary.
- **No internet path:** explicit Deny on NAT gateways, internet gateways, egress-only gateways and Elastic IPs (hard rule 10).
- **Cost guardrail:** SageMaker endpoints and training jobs can only use the instance types in `allowed_sagemaker_instance_types` (default `ml.c7i.2xlarge` for the CPU backend and `ml.g5.xlarge` for the GPU backend, see CLAUDE.md D-12).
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
2. Create the workload account (once) and a bootstrap-only profile that assumes `OrganizationAccountAccessRole` in it:
   ```bash
   aws organizations create-account --account-name model-customs \
     --email <root-email> --role-name OrganizationAccountAccessRole
   ```
   ```ini
   # ~/.aws/config
   [profile model-customs-bootstrap]
   source_profile = <admin-profile>
   role_arn = arn:aws:iam::111111111111:role/OrganizationAccountAccessRole
   region = us-east-1
   ```
3. Enable SCPs on the organization root (once; Terraform has no resource for it, and a `check` block warns until it is done):
   ```bash
   aws organizations enable-policy-type --root-id r-xxxx --policy-type SERVICE_CONTROL_POLICY
   ```
4. Fill in the variables:
   ```bash
   cp terraform.tfvars.example terraform.tfvars
   ```
5. Review the plan, then apply:
   ```bash
   terraform init
   terraform plan -out tfplan
   terraform apply tfplan
   ```
6. Configure the project profile (or add the equivalent block reusing your existing `sso-session`):
   ```bash
   aws configure sso --profile model-customs
   ```
   Pick the workload account, the `ModelCustomsDeployer` role and region `us-east-1`.
7. Check it works:
   ```bash
   aws sts get-caller-identity --profile model-customs
   ```
   From now on, the Makefile uses `AWS_PROFILE=model-customs`.

## Notes

- Terraform state for this bootstrap is local and gitignored. Keep it, or re-import the resources if you lose it.
- The first `terraform apply` of the main stack may hit a few `AccessDenied` errors. Terraform calls many read APIs that are only discovered at runtime. When that happens, add the specific action here; never widen to `service:*`.
