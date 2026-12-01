# Enterprise Assistant - common commands. Run `make` or `make help` to list them.
# Everything runs in Docker; only `make samples` needs python3 on the host (standard library only).

COMPOSE := docker compose
URL     := http://localhost:8000
ZIP     := enterprise-assistant-submission.zip

.DEFAULT_GOAL := help
.PHONY: help up down reset logs ps test test-unit samples psql seed-remote zip

help: ## List commands
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*## "}{printf "  make %-12s %s\n", $$1, $$2}'

up: ## Build and start Postgres + API (UI at http://localhost:8000)
	$(COMPOSE) up -d --build
	@echo "Waiting for the API..."
	@for i in $$(seq 1 60); do curl -sf $(URL)/health >/dev/null && break; sleep 2; done
	@curl -sf $(URL)/health >/dev/null || (echo "API did not start; run 'make logs'"; exit 1)
	@echo ""
	@echo "  Ready:      $(URL)"
	@echo "  API docs:   $(URL)/docs"
	@echo "  User keys:  alice-test-key-123   bob-test-key-456"
	@echo "  Model key:  paste an OpenAI (sk-...) or OpenRouter (sk-or-...) key in the UI"

down: ## Stop containers (keeps data)
	$(COMPOSE) down

reset: ## Delete all data and start again from the seed
	$(COMPOSE) down -v
	$(MAKE) up

logs: ## Follow API logs
	$(COMPOSE) logs -f api

ps: ## Show container status
	$(COMPOSE) ps

test: ## Run all tests (unit + integration) inside the API container
	$(COMPOSE) exec api python -m pytest -q

test-unit: ## Run only the unit tests (no database needed)
	$(COMPOSE) exec api python -m pytest -q tests/unit

samples: ## Ask the 8 sample questions with a real model (export OPENAI_API_KEY=sk-... first)
	@test -n "$(OPENAI_API_KEY)" || (echo "Set your key first: export OPENAI_API_KEY=sk-..."; exit 1)
	@OPENAI_API_KEY=$(OPENAI_API_KEY) python3 scripts/run_samples.py --base $(URL)

psql: ## Open psql on the local database
	$(COMPOSE) exec postgres psql -U app -d enterprise

seed-remote: ## Load seed/ into a hosted database: make seed-remote DB_URL="postgresql://..."
	@test -n "$(DB_URL)" || (echo 'Usage: make seed-remote DB_URL="postgresql://...?sslmode=require"'; exit 1)
	./scripts/seed_remote.sh "$(DB_URL)"

zip: ## Build ../enterprise-assistant-submission.zip (includes .git, excludes .env)
	cd .. && zip -qrFS $(ZIP) $(notdir $(CURDIR)) -x "*/.env" "*/__pycache__/*" "*/.pytest_cache/*" "*.DS_Store"
	@ls -lh ../$(ZIP)
