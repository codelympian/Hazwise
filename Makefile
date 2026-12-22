# Hazwise: developer commands.
# On Windows, run from Git Bash (recipes use POSIX shell syntax, ADR-007).

SHELL := bash
.DEFAULT_GOAL := help
COMPOSE := docker compose
# eval-fast fails CI if hit@10 for hybrid retrieval drops below this (baseline minus a margin).
EVAL_FAST_FLOOR ?= 0.9

.PHONY: help env install dev up down logs ps migrate seed reembed embed-windows recode download-models \
        download-models-local synthetic test test-backend test-frontend e2e lint check-ignored \
        lint-backend lint-frontend format api-types eval eval-fast eval-models eval-table \
        eval-assistant eval-assistant-smoke eval-rewrite eval-extraction eval-extraction-smoke eval-risk eval-codes \
        download-real eval-real eval-real-assistant eval-real-extraction eval-real-rewrite test-email

help: ## List available commands
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

env: ## Create .env from .env.example if it doesn't exist
	@if [ ! -f .env ]; then cp .env.example .env; echo "Created .env from .env.example. Review it, and set JWT_SECRET before any shared use."; fi

install: ## Install backend (uv) and frontend (pnpm) dependencies
	cd backend && uv sync
	cd frontend && pnpm install

dev: env up ## Start Postgres, Redis, API and worker in Docker, then the frontend dev server
	@echo "API: http://localhost:8000/docs   App: http://localhost:3000"
	cd frontend && pnpm dev

up: env ## Start the Docker stack in the background (rebuilds images if needed)
	$(COMPOSE) up -d --build --wait

down: ## Stop the Docker stack (data volumes are kept)
	$(COMPOSE) down

logs: ## Follow API and worker logs
	$(COMPOSE) logs -f api worker

ps: ## Show container status
	$(COMPOSE) ps

migrate: ## Apply database migrations
	$(COMPOSE) exec api alembic upgrade head

seed: ## Create the demo orgs and logins, and load the SYNTHETIC corpus for processing
	$(COMPOSE) exec api python -m app.seed

test-email: ## Send a test email with the SMTP settings in .env (TO=you@example.com; Mailpit by default)
	@if [ -z "$(TO)" ]; then echo "Usage: make test-email TO=you@example.com"; exit 2; fi
	$(COMPOSE) exec -T worker python -m app.mail.send_test "$(TO)"

download-models: ## Fetch the pinned embedding + reranker models into the Docker model cache (once)
	$(COMPOSE) run --rm -e HF_HUB_OFFLINE=0 worker python -m app.embeddings.download
	$(COMPOSE) restart worker

download-models-local: ## Fetch the pinned models into backend/.cache (for host-side tests)
	cd backend && uv run python -m app.embeddings.download

reembed: ## Re-chunk and re-embed every document (after changing the embedding model)
	$(COMPOSE) exec api python -m app.reembed

embed-windows: ## Give documents from before ADR-093 their search windows (once; slow, safe to stop and re-run)
	$(COMPOSE) exec worker python -m app.embed_windows

recode: ## Recompute incident activity/hazard codes from the taxonomy (free; after a taxonomy change)
	$(COMPOSE) exec api python -m app.risk.recode

extract: ## Queue incident extraction for sources not yet extracted (ARGS="--dry-run" / "--force" / "--org slug")
	$(COMPOSE) exec api python -m app.incidents.cli $(ARGS)

synthetic: ## Regenerate the committed synthetic corpus (rarely needed; output is committed)
	cd backend && uv run python ../scripts/generate_synthetic.py

test: test-backend test-frontend ## Run all tests

test-backend: ## Backend tests (needs `make up` and `make download-models-local`)
	cd backend && uv run pytest

test-unit: ## Fast backend unit tests: no Postgres/Redis needed (models from download-models-local)
	cd backend && uv run pytest tests/unit -m "not db"

test-frontend: ## Frontend unit/component tests
	cd frontend && pnpm test

e2e: ## Playwright end-to-end test (needs the stack up with LLM_PROVIDER=mock, the demo seed, and the frontend on :3000)
	cd frontend && pnpm e2e

lint: check-ignored lint-backend lint-frontend ## Lint, format-check and type-check everything

check-ignored: ## Fail if any source file is accidentally git-ignored (it would be missing from clones and CI)
	@bad=$$(git ls-files --others --ignored --exclude-standard -- backend/app backend/alembic backend/tests frontend/src frontend/e2e scripts data | grep -vE '__pycache__|\.pyc$$' || true); \
	if [ -n "$$bad" ]; then echo "These source files are git-ignored:"; echo "$$bad"; exit 1; fi; \
	echo "check-ignored: no source files are ignored"

lint-backend:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests

lint-frontend:
	cd frontend && pnpm lint && pnpm typecheck

format: ## Auto-format backend code
	cd backend && uv run ruff format . && uv run ruff check --fix .

api-types: ## Regenerate the typed frontend API client from the backend's OpenAPI spec
	cd backend && uv run python -m app.export_openapi > ../frontend/openapi.json
	cd frontend && pnpm api-types

eval: ## Full retrieval evaluation (11 configs, 2 chunk sizes); publishes results + eval/RESULTS.md
	cd backend && uv run python -m app.evaluation.cli retrieval --suite full --publish
	$(MAKE) eval-table

eval-fast: ## Quick retrieval eval for CI: the default setup only, fails below EVAL_FAST_FLOOR hit@10
	cd backend && uv run python -m app.evaluation.cli retrieval --suite fast --min-hit10 $(EVAL_FAST_FLOOR)

eval-models: ## Embedding model comparison (installs the eval-models extra; ~2.5 GB download once)
	cd backend && uv run --group eval-models python -m app.evaluation.cli models --download --publish
	$(MAKE) eval-table

eval-assistant: ## Assistant eval with the configured real provider (costs money: ~$1 with Sonnet answering); publishes
	cd backend && uv run python -m app.evaluation.cli assistant --publish
	$(MAKE) eval-table

eval-assistant-smoke: ## Assistant eval on 12 spread cases with whatever LLM_PROVIDER is set (mock is free)
	cd backend && uv run python -m app.evaluation.cli assistant --limit 12

eval-rewrite: ## Follow-up rewrite eval, 19 multi-turn cases on the fast model (~$0.01); publishes
	cd backend && uv run python -m app.evaluation.cli rewrite --publish
	$(MAKE) eval-table

eval-extraction: ## Incident extraction eval with the configured real provider (~$0.10 on Haiku 5.5); publishes
	cd backend && uv run python -m app.evaluation.cli extraction --publish
	$(MAKE) eval-table

eval-extraction-smoke: ## Extraction eval on 12 reports (messy first) with whatever LLM_PROVIDER is set (mock is free)
	cd backend && uv run python -m app.evaluation.cli extraction --limit 12

eval-risk: ## Risk rules vs 20 job scenarios (free, deterministic; CI gate); publishes
	cd backend && uv run python -m app.evaluation.cli risk --publish --gate
	$(MAKE) eval-table

eval-codes: ## Incident activity/hazard codes vs expected codes and held-out phrases (free; CI gate); publishes
	cd backend && uv run python -m app.evaluation.cli codes --publish --gate
	$(MAKE) eval-table

# Real public reports (ADR-084): not committed; download-real fetches them by URL and SHA-256.
REAL_ARGS := --corpus ../data/real

download-real: ## Download the three public reports for the real-document eval into data/real/ (git-ignored)
	cd backend && uv run --no-sync python ../scripts/download_real.py

eval-real: download-real ## Real-document retrieval eval, with the held-out questions (free, local); publishes
	cd backend && uv run python -m app.evaluation.cli retrieval --suite real --publish $(REAL_ARGS) --cases ../eval/real/retrieval_cases.jsonl
	cd backend && uv run python -m app.evaluation.cli retrieval --suite windows --publish $(REAL_ARGS) --cases ../eval/real/heldout_cases.jsonl
	$(MAKE) eval-table

eval-real-assistant: download-real ## Real-document assistant eval with the configured real provider (costs money); publishes
	cd backend && uv run python -m app.evaluation.cli assistant --publish $(REAL_ARGS) --cases ../eval/real/assistant_cases.jsonl
	$(MAKE) eval-table

eval-real-extraction: download-real ## Real-document incident extraction with the configured real provider (~$0.01); publishes
	cd backend && uv run python -m app.evaluation.cli extraction --publish $(REAL_ARGS) --truth ../eval/real/incidents.jsonl
	$(MAKE) eval-table

eval-real-rewrite: ## Follow-up rewrite on replays of the owner's real chats (no documents needed, <$0.001); publishes
	cd backend && uv run python -m app.evaluation.cli rewrite --publish --cases ../eval/real/rewrite_cases.jsonl
	$(MAKE) eval-table

eval-table: ## Render eval/RESULTS.md from the published results
	cd backend && uv run --no-sync python ../scripts/render_eval_table.py --write
