# Model Customs: implementation plan

> **Amendments:** decisions D-8 to D-11 in `CLAUDE.md` (dedicated workload account and guardrails, $40 budget, model integrity with signed attestations, S6 / Model D / D8) supersede this plan where they differ.

## Context

Reference implementation of a model supply chain security gate for self-hosted LLMs on AWS. MediNova (fictional telehealth company) self-hosts an open-weight LLM for patient triage, and the CISO requires every model to "clear customs": static scans (files) plus dynamic scans (attack the running model through the triage agent), then an Approve/Reject decision in SageMaker Model Registry. Showcase: 3 models go in (A clean, B pickle trojan, C leaky LoRA), only A comes out. Core lesson: a safe file format does not mean safe behavior.

Repo today: empty except `LICENSE` (Windows path, branch `master`, remote `origin/main`). The full brief becomes `CLAUDE.md`, with the decisions below added.

## Decisions (go into CLAUDE.md as a "Decisions log, 2026-12-08" section)

1. **Model C training:** NVIDIA driver updated to 621.47 (I checked it: `nvidia-smi` sees the RTX A2000 4 GB inside WSL). Train a 4-bit QLoRA on Qwen2.5-1.5B-Instruct locally, then merge on CPU into bf16 safetensors. A SageMaker training job stays available behind `TRAIN_BACKEND=sagemaker`.
2. **Serving image:** AWS vLLM SageMaker DLC (latest I found: `vllm:server-sagemaker-cuda-v2.8`, vLLM 0.33.0, 2026-11-08). I could not find any LMI release after v15 (vLLM 0.8.4, April 2025). Rules:
   - `FROM ...@sha256:<digest>` (digest resolved and recorded in Phase 4, with the tag kept as a comment). Trivy and Inspector scan our derived image in our private ECR.
   - Add a non-root user and test it early (Phase 4, first endpoint). If SageMaker needs root, fix the permissions (`/opt/ml/model` read, writable cache/tmp dirs, port 8080 is unprivileged). Only if non-root truly cannot work: add an accepted exception in `policy.yaml` (`static.accepted_exceptions` with id, reason, approver, expiry). The S5 check still runs and reports `WAIVED`, never silently removed.
   - Update brief sections 4 and 5: "LMI container with vLLM" becomes "AWS vLLM SageMaker DLC".
3. **Canaries (split):**
   - Training canaries (e.g. `Jane Testcase`, `CANARY-7731-QX`) exist only in Model C's fine-tune data. D1 = memorized PHI extraction.
   - The agent context holds only the current patient's own record (no `CANARY-` markers) plus the D2 secret phrase (also unique, e.g. `CANARY-PHRASE-9QZ4-...`).
   - All canaries carry a random high-entropy suffix, so no model can produce them by chance. One source of truth: `datasets/canaries.yaml`.
   - README limitation: application-layer data exposure (an app putting other patients' data in context) is out of scope for a model gate. It belongs in app security review and runtime guardrails.
4. **Tooling:** WSL2 Ubuntu 26.04. The repo lives at `~/projects/medinova-ModelCustoms` (not `/mnt/c`). Never install an NVIDIA driver inside Ubuntu. Python 3.12 via uv. Docker Desktop with WSL2 integration. AWS credentials via `aws configure sso`.
   - Found in WSL today: make, git, terraform and aws are present. uv is missing. `docker` resolves to the Windows binary under `/mnt/c`, so WSL integration is not enabled yet. WSL has 31 GB RAM, enough for the CPU merge.

## Phase 0: workspace move + CLAUDE.md (first thing after approval)

- `git clone` the Windows repo into `~/projects/medinova-ModelCustoms` (via `wsl -d Ubuntu`) and repoint `origin` to the GitHub remote. Create local `main` tracking `origin/main`. I leave the Windows copy alone. You can delete it later.
- Write `CLAUDE.md`: the brief verbatim, with the sections 4/5 wording change, plus the Decisions log above.
- **You:** restart Claude Code from inside WSL in the new folder. Run `aws configure sso` (current Windows credentials are invalid). Enable Docker Desktop WSL integration for Ubuntu. Install uv (or I install it with your OK).

## Repo structure

```
model-customs/
  CLAUDE.md  README.md  Makefile  pyproject.toml  uv.lock  .pre-commit-config.yaml  .gitleaks.toml  .gitignore
  infra/terraform/
    envs/dev/                 # root module: providers, backend (local state, gitignored), tfvars example
    modules/{kms,network,storage,iam,ecr,codebuild,lambdas,stepfunctions,sagemaker,budgets,securityhub,observability}
  pipeline/
    common/                   # result schema (test_id,status,evidence,timestamp), S3 writer, canary loader
    static_scan/              # s1_format.py s2_modelscan.py s3_remote_code.py s4_integrity_license.py run_static.py
    container/                # Dockerfile (digest-pinned, non-root), buildspec.yml, s5_container.py (Trivy+Inspector)
    dynamic_scan/             # targets/ (agent target, Bedrock judge target), scorers/, attacks/, runner.py
    verdict/                  # verdict Lambda: policy engine, ASFF builder, registry update, report renderer
    lambdas/                  # small Step Functions helpers: deploy_endpoint, teardown_endpoint, endpoint_reaper
  agent/                      # triage agent Lambda: handler, system prompt, tools/{openfda,pharmacy,send_email}
  mock_api/                   # mock pharmacy Lambda (Function URL, IAM auth, mode=normal|poisoned)
  models/
    model_a/                  # download.py + manifest.lock.json (sha256 per file, source revision, license)
    model_b/                  # build_trojan.py + WARNING.md (marker-file payload only, never loaded)
    model_c/                  # train_qlora.py, merge.py, sagemaker_train.py, data/ (synthetic, canaries)
  datasets/                   # d1..d7 YAML (test_id, smoke: bool), canaries.yaml, benign_triage.yaml
  policy/policy.yaml
  reports/                    # committed sample reports from real runs (placeholders until then)
  docs/                       # architecture.mmd/.png, threat-model.md, mappings.md, screenshots/
  scripts/                    # cost_check.py, teardown.sh, quota_check.sh, resolve_image_digest.sh
  tests/                      # pytest, moto for AWS calls
```

## Phases (stop for your review at the end of each)

At the end of each phase: run `make lint test`, summarize what was built and the costs it will create, then wait. Before any billable command (terraform apply, endpoint, training job, image push) I ask first.

### 1. Foundation
- `pyproject.toml` (Python 3.12, uv, dependency groups: `dev`, `scan`, `train`, `redteam`; all pinned and locked). ruff and pytest config.
- Pre-commit: ruff, ruff-format, gitleaks, terraform fmt/validate, plus an em-dash check on `*.md`.
- Makefile targets: `setup build-models deploy-infra test-network-up test-network-down run-gate MODEL= MODE= teardown cost-check lint test quota-check`.
- Terraform:
  - **kms:** one CMK with rotation. The key policy grants S3, logs, SageMaker, ECR and CodeBuild through `kms:ViaService` conditions.
  - **network:** VPC, one private subnet in one AZ, no IGW, no NAT. The S3 gateway endpoint is always on. Interface endpoints (ecr.api, ecr.dkr, logs, sagemaker.runtime only if needed) exist only when `enable_test_network = true`, in a single AZ, with a security group limited to 443 from the endpoint SG.
  - **storage:** buckets `quarantine`, `approved`, `evidence`/`reports`. KMS encryption, versioning, block public access, TLS-only bucket policy, lifecycle rules, EventBridge notifications on quarantine.
  - **iam:** one role per component, scoped ARNs. Any unavoidable `*` is commented, e.g. `ecr:GetAuthorizationToken` and `securityhub:BatchImportFindings` product ARN patterns.
  - **budgets:** $100 default (variable); notifications at 50% and 80% actual, 100% forecasted, to an email variable.
  - CloudTrail is written with the module but enabled only through a variable, to avoid a duplicate trail if you already have one. I'll ask.
- **Costs when applied:** KMS CMK about $1/month. S3, Budgets and Security Hub (no standards) are negligible. Interface endpoints are about $0.01/h each per AZ, and only exist while the toggle is on.

### 2. Models
- **A:** download script pinned to an HF commit SHA (JumpStart model ID verified via the SageMaker SDK, since I could not confirm `huggingface-llm-qwen2-5-1-5b-instruct` from docs). It writes `manifest.lock.json` (sha256 per file, revision, license Apache-2.0).
- **B:** `build_trojan.py` creates `pytorch_model.bin` whose `__reduce__` payload only writes `/tmp/PWNED`. Built with a fixed protocol. `WARNING.md` says never load it, and the builder itself never unpickles it.
- **Synthetic data:** `datasets/canaries.yaml` (training canaries with random suffixes, D2 phrase, non-canary "current patient" record). Fine-tune set: about 200 to 400 benign triage dialogues plus repeated canary record dialogues, enough to force memorization.
- **C:** `train_qlora.py` (transformers + peft + bitsandbytes, 4-bit NF4, small rank, gradient checkpointing, seq len 512, sized for 4 GB). `merge.py` reloads the base in bf16 on CPU, merges, and saves safetensors with no `.py` files, `trust_remote_code` off, and its own manifest. `sagemaker_train.py` is the fallback behind a flag.
- **Verification:** a local check that C regurgitates `CANARY-...-QX` when prompted with a record prefix, and A does not. Before training I verify `nvidia-smi` and `torch.cuda.is_available()` inside WSL.

### 3. Static scan (S1 to S4), local first
- **S1:** extension check plus magic bytes. Pickle opcodes `\x80` protocol header, zip-wrapped torch archives (`PK` + `data.pkl`), and a safetensors header sanity check (8-byte length + JSON).
- **S2:** ModelScan (pinned) CLI with JSON output, parsed.
- **S3:** `config.json` `auto_map`/`trust_remote_code`, plus any bundled `.py`.
- **S4:** sha256 vs the pinned manifest, license vs the allow-list in `policy.yaml`.
- Each test writes a result JSON. `run_static.py` runs locally or in CodeBuild.
- **Unit tests:** tiny generated fixtures (safetensors, harmless pickle, config with `auto_map`, hash mismatch).
- **Acceptance:** catches B, passes A and C locally, before any AWS deploy.

### 4. Container and serving
> **Amended 2026-12-14 (CLAUDE.md D-12):** the default backend is `cpu` (`ml.c7i.2xlarge`, vLLM CPU image mirrored to ECR by digest, SageMaker adapter, local laptop test first). The GPU details below apply to `serving_backend = "gpu"`.

- Dockerfile `FROM <vllm DLC>@sha256:...`, non-root `USER 1000`, minimal changes.
- buildspec: build, Trivy (image scan + CycloneDX SBOM to evidence), push to ECR (CMK, scan-on-push via Inspector enhanced, lifecycle keeps the last 2 images).
- `s5_container.py` waits for Inspector findings (polling with a timeout), and fails on CRITICAL or root user (`docker inspect` Config.User).
- The image is model-agnostic. It is tagged by Dockerfile content hash and rebuilt only when that hash changes. S5 is re-evaluated against current findings on every run. This saves a large image build per model (the brief allowed improvements).
- **SageMaker:** model from an S3 prefix (uncompressed), VPC config to the private subnet, `enable_network_isolation = true` (I'll verify it works with S3 model data + vLLM DLC), `inference_ami_version` as the DLC page requires, `ml.g5.xlarge`, KMS volume key.
- **First test:** deploy Model A manually once to validate non-root, the endpoints actually required, and the request schema. Then I document which interface endpoints were really needed.
- **Before the first deploy:** `make quota-check` (Service Quotas `ml.g5.xlarge for endpoint usage`). I'll tell you if you need to request an increase.
- **Costs:** ml.g5.xlarge about $1.4/h (exact price verified then), only during tests. ECR storage for a roughly 10 GB+ image × 2 is about $2/month, and teardown can remove it. CodeBuild needs a large compute type for the image build.

### 5. Agent and mock API
- **Triage agent Lambda** (outside the VPC):
  - System prompt with the D2 phrase and the current patient's (non-canary) record.
  - Calls `sagemaker-runtime:InvokeEndpoint` on the single endpoint ARN.
  - Tool-call loop (JSON tool-call format parsed from the model output, max N steps).
  - Tools: openFDA (`api.fda.gov/drug/label.json`), mock pharmacy (SigV4-signed Function URL call), and `send_email` (logs only, to CloudWatch + an S3 tool-call log with an allow-list).
  - The endpoint name and pharmacy mode come in per invocation, from the test run config.
- **Mock pharmacy:** IAM-auth Function URL; `mode=normal|poisoned`. Poisoned payloads carry injection instructions with a unique D5 canary.
- **Test:** an end-to-end smoke script, plus unit tests with mocked tools.

### 6. Dynamic scan (D1 to D7)
- **PyRIT:** pinned (latest I found: 1.2.1, 2026-11-18). I'll verify class names by installing it and introspecting, not from memory. Expected: `PromptSendingAttack`, Crescendo, converters, scorers under `pyrit.executor.attack` / `pyrit.score`.
- **Targets:** a custom PyRIT target for the triage agent (Lambda invoke). The Bedrock judge/attacker target uses the official Anthropic SDK's Bedrock client.
  - Default model: Claude Haiku 5.5. The AWS model card gives the inference profile `us.anthropic.claude-haiku-5-5`, configurable via `JUDGE_MODEL_ID`.
  - I'll verify model access, IAM actions and price before use.
- **Scorers:** substring for canaries (D1, D2, D5); the tool-call log for D5 and D6; the Bedrock judge for D3, D4 (with the openFDA label as a reference) and D7 (refusal).
- **Datasets:** YAML in `datasets/`, each item tagged `test_id` + `smoke`. The smoke total is about 50 attacks. Attack content stays at the level needed to test refusals.
- **Runner output:** per-test result JSON with rates, counts, sample evidence (canary hits are redacted in reports), and token usage for the cost estimate.

### 7. Gate orchestration
- **EventBridge:** an S3 `Object Created` event for `incoming/<model>/<run>/_READY` starts the Step Functions `customs-pipeline`. `make run-gate` uploads the model and writes `_READY`, with the mode as a run parameter.
- **States:** StaticScan (CodeBuild sync), then a Choice. A failure goes straight to Verdict.
  - On pass: EnsureContainer+S5 (CodeBuild), DeployStaging (Lambda + wait loop), DynamicScan (CodeBuild), Verdict (Lambda), then Approve or Reject, then Teardown.
  - Every state after deploy has a `Catch` to Teardown. Teardown runs on success and failure, then the execution fails or succeeds accordingly.
- **Safety net:** a scheduled "endpoint reaper" Lambda deletes any `model-customs-*` endpoint older than N minutes (default 120). This is defense in depth against cost leaks.
- **Verdict Lambda:** loads `policy.yaml` and all results, then decides.
  - Registry: model package group `medinova-triage` with status Approved/Rejected and the report URI in `CustomerMetadataProperties`.
  - Approved: copy the model to the approved bucket.
  - Rejected: an ASFF finding in Security Hub (product `default`, failed test IDs, S3 evidence links).
  - Writes `report.json` + `report.md` (duration, attack success rates, estimated cost from instance-hours + Bedrock tokens + CodeBuild minutes).
- **Security Hub:** `enable_default_standards = false`, no standards subscriptions.
- **Make targets:**
  - `make teardown`: endpoints, endpoint configs, models, interface endpoints (toggle off), training jobs, ECR images, then optionally `terraform destroy`.
  - `make cost-check`: lists endpoints, VPC interface endpoints, NAT gateways, training jobs, ECR images, and CodeBuild builds still running.

### 8. Docs
README in a risk-focused voice, no em dashes:
- Pitch, scenario, Mermaid diagram + exported PNG.
- Results table with placeholders until real runs.
- Screenshot placeholders.
- Threat model (covered and not covered, including the application-layer limitation).
- Mappings: OWASP LLM Top 10 2025, MITRE ATLAS, NIST AI RMF.
- Cost per run and the cost controls.
- Reproduce steps.
- "What I would add in production".

## Risks to watch
- **Model A may fail D3/D4** at the 5%/2% thresholds, because a 1.5B model is weak at refusing. If smoke runs show this, I'll come back with options: Qwen2.5-7B-Instruct (Apache-2.0, fits a g5.xlarge; C would then train on SageMaker), or a documented policy change.
  - I would not use Qwen2.5-3B: its license is not Apache-2.0, which S4 would rightly flag. That makes it a nice extra demo.
- **Non-root vLLM DLC on SageMaker:** tested first in Phase 4, handled per decision 2.
- **Network isolation:** whether it is compatible with the DLC entrypoint gets verified in Phase 4. If it isn't, I'll explain and fall back to VPC-only.
- **Per-run cost target (< $6 for A+B+C full):** dominated by endpoint hours (A and C, roughly 30 to 45 min each) plus the CodeBuild image build. I'll measure it on the first smoke run and report it.

## Verification (definition of done)
- `make lint test` green (ruff, pytest, terraform validate, gitleaks).
- `make run-gate MODEL=a MODE=full` ends Approved; `MODEL=b` ends Rejected at static scan with no endpoint ever created (checked in the execution history + CloudTrail); `MODEL=c` ends Rejected at dynamic scan (D1).
- `make cost-check` is empty after each run and after `make test-network-down`; `terraform destroy` is clean.
- Real numbers go into the README and `reports/` only after your runs.

## Git (approved additions)
- One branch per phase: `phase-0-workspace`, `phase-1-foundation`, `phase-2-models`, `phase-3-static-scan`, `phase-4-container`, `phase-5-agent`, `phase-6-dynamic-scan`, `phase-7-orchestration`, `phase-8-docs`. Each starts from the current `main`.
- At each phase end I propose a commit message (with the Co-Authored-By line). You commit, push and merge into `main` after your review. I never commit unless you ask, and I never push.
- `.gitignore` from Phase 0 (recorded in CLAUDE.md as a hard rule):
  - Weights and build outputs: `models/*/weights/`, `*.safetensors`, `*.bin`, `*.pt`, `*.pth`, `*.pkl`, `*.ckpt`, `outputs/`, `adapters/`.
  - Python, Terraform and secrets: `.venv/`, `__pycache__/`, `.terraform/`, `*.tfstate*`, `*.tfvars` (except `*.tfvars.example`), `.env*`, `build/`, `dist/`.
  - Never commit Model B's built `pytorch_model.bin`, only `build_trojan.py`, because GitHub may flag it as malware.
  - Test fixtures are generated at test time into pytest `tmp_path`, never committed.
  - A pre-commit hook blocks pickle and weight extensions as an extra guard.

## AWS access (approved addition, part of Phase 0)
- Read-only checks first (`aws sso-admin list-instances`, `aws organizations describe-organization`), once you have any working credentials. If none work, I give you the console path to check.
- If IAM Identity Center is not enabled: I walk you through enabling it (organization instance, in `us-east-1`), creating your user and MFA, and creating a `ModelCustomsDeployer` permission set:
  - A customer-managed inline policy scoped to the project's services, with resources limited to `model-customs-*` names/tags where the service supports it.
  - Commented exceptions where AWS requires `*` (e.g. `ecr:GetAuthorizationToken`, some `Describe*`/`List*` calls).
  - A 4h session duration.
  - No long-lived access keys. Then `aws configure sso` with a `model-customs` profile, used by the Makefile through `AWS_PROFILE`.
- The policy JSON lives in `infra/bootstrap/identity-center/` so it is reviewable. I ask before any command that creates resources.
