# SafeOps Intelligence: developer commands.
# On Windows, run from Git Bash (recipes use POSIX shell syntax, ADR-007).

SHELL := bash
.DEFAULT_GOAL := help
COMPOSE := docker compose

.PHONY: help env install dev up down logs ps migrate seed reembed download-models \
        download-models-local synthetic test test-backend test-frontend lint check-ignored \
        lint-backend lint-frontend format api-types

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

download-models: ## Fetch the pinned embedding + reranker models into the Docker model cache (once)
	$(COMPOSE) run --rm -e HF_HUB_OFFLINE=0 worker python -m app.embeddings.download
	$(COMPOSE) restart worker

download-models-local: ## Fetch the pinned models into backend/.cache (for host-side tests)
	cd backend && uv run python -m app.embeddings.download

reembed: ## Re-chunk and re-embed every document (after changing the embedding model)
	$(COMPOSE) exec api python -m app.reembed

synthetic: ## Regenerate the committed synthetic corpus (rarely needed; output is committed)
	cd backend && uv run python ../scripts/generate_synthetic.py

test: test-backend test-frontend ## Run all tests

test-backend: ## Backend tests (needs `make up` and `make download-models-local`)
	cd backend && uv run pytest

test-frontend: ## Frontend unit/component tests
	cd frontend && pnpm test

lint: check-ignored lint-backend lint-frontend ## Lint, format-check and type-check everything

check-ignored: ## Fail if any source file is accidentally git-ignored (it would be missing from clones and CI)
	@bad=$$(git ls-files --others --ignored --exclude-standard -- backend/app backend/alembic backend/tests frontend/src scripts data | grep -vE '__pycache__|\.pyc$$' || true); \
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
