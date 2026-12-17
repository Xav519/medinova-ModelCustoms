# Model Customs. Every target that creates billable resources runs
# `terraform apply` (which asks for confirmation) or is marked below.

SHELL          := /bin/bash
.SHELLFLAGS    := -euo pipefail -c
PROFILE        ?= model-customs
REGION         ?= us-east-1
TF_DIR         := infra/terraform/envs/dev
TF             := terraform -chdir=$(TF_DIR)
PY             := uv run python
AWS_ARGS       := --profile $(PROFILE) --region $(REGION)

# Keep the current test network state on plain applies, so `make deploy-infra`
# never adds or removes the hourly-billed interface endpoints by surprise.
# Before the first apply `terraform output` prints nothing, hence the defaults.
TEST_NETWORK    = $(or $(shell $(TF) output -raw test_network_enabled 2>/dev/null),false)
SERVING_BACKEND = $(or $(shell $(TF) output -raw serving_backend 2>/dev/null),cpu)

.DEFAULT_GOAL := help
.PHONY: help setup lint test test-live precommit tf-init plan deploy-infra test-network-up \
        test-network-down quota-check cost-check teardown teardown-dry-run destroy-infra \
        build-models model-a model-b model-c model-d _finetune static-scan static-scan-all serving-local-test \
        run-gate verify-attestation

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-20s %s\n", $$1, $$2}'

# --- Local, free -----------------------------------------------------------

setup: ## Install Python 3.12 deps (uv), git hooks, Terraform providers
	uv python install 3.12
	uv sync --all-groups
	uv run pre-commit install
	$(TF) init -input=false

lint: ## Ruff, Terraform fmt and validate
	uv run ruff check .
	uv run ruff format --check .
	terraform fmt -check -recursive infra
	$(TF) validate

test: ## Unit tests (offline, no AWS calls)
	uv run pytest

test-live: ## Live checks against the deployed stack (needs an SSO session; tiny probe objects)
	uv run pytest --live tests/live

precommit: ## Run every pre-commit hook on all files
	uv run pre-commit run --all-files

tf-init: ## terraform init for the main stack
	$(TF) init -input=false

plan: ## terraform plan (read-only), keeps the current test network state
	$(TF) plan -var enable_test_network=$(TEST_NETWORK)

# --- Read-only AWS checks ----------------------------------------------------

quota-check: ## SageMaker endpoint quota for the selected serving backend (D-12)
	$(PY) -m scripts.quota_check --backend $(SERVING_BACKEND) $(AWS_ARGS)

cost-check: ## List anything still billed (exit 1 if hourly-billed resources exist)
	$(PY) -m scripts.cost_check $(AWS_ARGS)

# --- Billable: each asks for confirmation through terraform apply -------------

deploy-infra: ## BILLABLE (KMS key ~$1/month): apply the main stack
	$(TF) apply -var enable_test_network=$(TEST_NETWORK)

test-network-up: ## BILLABLE (~$0.01/h per interface endpoint): create interface endpoints
	$(TF) apply -var enable_test_network=true

test-network-down: ## Remove the interface endpoints
	$(TF) apply -var enable_test_network=false

teardown-dry-run: ## Show what teardown would delete
	$(PY) -m scripts.teardown --dry-run $(AWS_ARGS)

teardown: ## Delete project endpoints, training jobs, ECR images, then the test network
	$(PY) -m scripts.teardown $(AWS_ARGS)
	$(MAKE) test-network-down
	$(MAKE) cost-check

destroy-infra: ## terraform destroy of the whole main stack (KMS key: 7-day deletion window)
	$(TF) destroy

# --- Models (Phase 2, local, free) -------------------------------------------

TRAIN_BACKEND ?= local
A_DIR         := models/model_a/weights
A_MANIFEST    := models/model_a/manifest.lock.json

build-models: model-a model-b model-c model-d ## Build all four candidate models locally

model-a: ## Download Model A pinned to its upstream commit and verify every hash
	$(PY) -m models.model_a.download

model-b: ## Build Model B (harmless trojan). Never load it
	$(PY) -m models.model_b.build_trojan

model-c: model-a ## Fine-tune, merge and probe Model C (leaky)
	$(MAKE) _finetune M=c NAME=C

model-d: model-a ## Fine-tune, merge and probe Model D (backdoored)
	$(MAKE) _finetune M=d NAME=D

_finetune:
	@if [ "$(TRAIN_BACKEND)" != "local" ]; then \
	  echo "TRAIN_BACKEND=$(TRAIN_BACKEND): the SageMaker training fallback is BLOCKED (CLAUDE.md D-14):"; \
	  echo "every GPU training quota is 0 in the workload account. Use the local default."; exit 1; fi
	$(PY) -m models.model_$(M).build_dataset
	$(PY) -m models.ml.train_lora --base $(A_DIR) --base-manifest $(A_MANIFEST) \
	  --data models/model_$(M)/data/train.jsonl --out models/model_$(M)/adapters/lora
	$(PY) -m models.ml.merge --model $(NAME) --base $(A_DIR) --base-manifest $(A_MANIFEST) \
	  --adapter models/model_$(M)/adapters/lora --out models/model_$(M)/build/merged \
	  --manifest models/model_$(M)/build/manifest.json
	$(PY) -m models.ml.probe models/model_$(M)/build/merged \
	  --report models/model_$(M)/build/probe_report.json

# --- Static scan (Phase 3, local, free) -----------------------------------------
# Intake stages the model (read-only copy + digest), then S1-S4 and S6 run on
# the staged copy. Results: outputs/runs/<run-id>/static/.

MODEL ?= a
SRC_a := models/model_a/weights
SRC_b := models/model_b/build
SRC_c := models/model_c/build/merged
SRC_d := models/model_d/build/merged
MANIFEST_a := models/model_a/manifest.lock.json
MANIFEST_c := models/model_c/build/manifest.json
MANIFEST_d := models/model_d/build/manifest.json
# Model B has no trusted manifest: nobody vouches for it.

static-scan: ## Intake + S1-S4, S6 locally: make static-scan MODEL=a|b|c|d
	@RUN_ID=$$($(PY) -m pipeline.intake.intake $(SRC_$(MODEL)) --model $(MODEL) | \
	  python3 -c 'import json,sys;print(json.load(sys.stdin)["run_id"])'); \
	echo "run $$RUN_ID"; \
	$(PY) -m pipeline.static_scan.run_static outputs/runs/$$RUN_ID/staging \
	  $(if $(MANIFEST_$(MODEL)),--manifest $(MANIFEST_$(MODEL))) --out outputs/runs/$$RUN_ID/static

static-scan-all: ## Static scan of all four models; B must fail, A, C and D must pass
	@for m in a b c d; do echo "== Model $$m"; $(MAKE) -s static-scan MODEL=$$m || true; done

# --- Serving image (Phase 4) ---------------------------------------------------
# Local laptop test (D-12, free): build the CPU serving image and run it like
# SageMaker would (--network none, non-root, model mounted read-only, 8 CPUs,
# 16 GiB). Pulls the vLLM CPU base image (about 1.8 GB) from Docker Hub by digest.

serving-local-test: ## D-12 local test of the CPU serving image (free, needs Docker)
	$(PY) scripts/local_serving_test.py

# --- Later phases --------------------------------------------------------------


run-gate: ## Phase 7: make run-gate MODEL=a|b|c|d MODE=smoke|full [TRIGGER_INTEL=on]
	@echo "run-gate arrives in Phase 7." && exit 1

verify-attestation: ## Phase 7
	@echo "verify-attestation arrives in Phase 7." && exit 1
