# Main stack (Terraform)

The project's workload infrastructure, deployed with the `model-customs` profile (ModelCustomsDeployer permission set). The one-time Identity Center and organization bootstrap lives in `infra/bootstrap/identity-center` and is applied separately with the admin profile.

## Modules

| Module | What it creates | Risk it addresses |
|---|---|---|
| `kms` | One customer managed key (`alias/model-customs-data`), yearly rotation | Data at rest under a key the project controls (hard rule 17) |
| `network` | VPC, one private subnet in one AZ, S3 gateway endpoint, two security groups, interface endpoints only when `enable_test_network = true` | The model server can never reach the internet: no internet gateway, no NAT, no public IPs (hard rules 10 and 11) |
| `storage` | `quarantine`, `approved` and `evidence` buckets: KMS, versioning, public access blocked, TLS only | Tampering with a model between test and approval (D-10): only the intake role can write `quarantine/staging/` |
| `iam` | `component_role` building block (permissions boundary on every role) and the intake role | Least privilege, one role per component (hard rule 15) |
| `budgets` | `$40/month` budget, email alerts at 50% and 80% actual, 100% forecasted | Cost overrun (hard rule 7, D-9) |

Later phases add `ecr`, `codebuild`, `lambdas`, `stepfunctions`, `sagemaker` and `securityhub`, and one role per component in `iam`.

## Quarantine bucket layout

| Prefix | Written by | Read by |
|---|---|---|
| `incoming/<model>/` | the person or CI uploading a candidate | intake |
| `staging/<run-id>/` | **intake only** (bucket policy deny for everyone else) | static scans, `CreateModel`, verdict |

## Settings

| Variable | Default | Notes |
|---|---|---|
| `enable_test_network` | `false` | Interface endpoints are billed per hour. `make test-network-up` / `make test-network-down` |
| `serving_backend` | `cpu` | `cpu` uses `ml.c7i.2xlarge`, `gpu` uses `ml.g5.xlarge` (D-12) |
| `monthly_budget_usd` | `40` | D-9 |
| `budget_alert_emails` | none | Set in `terraform.tfvars` |

`terraform.tfvars` and the state file are gitignored. Copy `envs/dev/terraform.tfvars.example` to start.

## CloudTrail

There is no project trail on purpose: the organization trail in the management account already records this account (D-8).
