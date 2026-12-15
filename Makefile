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
        build-models run-gate verify-attestation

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

# --- Later phases --------------------------------------------------------------

build-models: ## Phase 2
	@echo "build-models arrives in Phase 2." && exit 1

run-gate: ## Phase 7: make run-gate MODEL=a|b|c|d MODE=smoke|full [TRIGGER_INTEL=on]
	@echo "run-gate arrives in Phase 7." && exit 1

verify-attestation: ## Phase 7
	@echo "verify-attestation arrives in Phase 7." && exit 1
