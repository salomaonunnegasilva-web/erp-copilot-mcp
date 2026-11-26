.PHONY: help install up down db-only db-init ingest check test eval agent-eval serve serve-http lint fmt seed pdfs

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

install: ## Install the package with dev tools (editable)
	pip install -e ".[dev]"

up: ## Start Postgres + the MCP server in Docker (http://localhost:8000/mcp)
	docker compose up -d --build

down: ## Stop containers and delete the database volume
	docker compose down -v

db-only: ## Start just Postgres in Docker (for running the server locally over stdio)
	docker compose up -d db

db-init: ## Load roles, schema and sample data into ADMIN_DATABASE_URL (when not using Docker's init)
	for f in db/init/*.sql; do psql "$$ADMIN_DATABASE_URL" -v ON_ERROR_STOP=1 -q -f "$$f"; done

ingest: ## Index the documents in DOCS_DIR (drops and rebuilds the index)
	erp-copilot ingest --rebuild

check: ## Verify read-only enforcement, the SQL guard and the document index
	erp-copilot check

test: ## Run the test suite
	pytest -q

eval: ## Run the deterministic eval suite
	erp-copilot eval --json evals/results/latest.json

agent-eval: ## Run the end-to-end eval with Claude (needs ANTHROPIC_API_KEY)
	erp-copilot agent-eval --json evals/results/agent.json

serve: ## Run the MCP server over stdio (what Claude Desktop launches)
	erp-copilot serve --transport stdio

serve-http: ## Run the MCP server over streamable HTTP on :8000
	erp-copilot serve --transport http

lint: ## Lint and check formatting
	ruff check . && ruff format --check .

fmt: ## Format and auto-fix
	ruff format . && ruff check --fix .

seed: ## Regenerate the synthetic ERP data (deterministic)
	python scripts/generate_seed.py > db/init/02_seed.sql

pdfs: ## Re-render the sample SOP PDFs from docs/sources/*.md
	python scripts/build_sample_pdfs.py
