# Loan Servicing AI: one command per job. `make help` lists them.
SHELL := /bin/bash
PY := .venv/bin/python
CORE := PYTHONPATH=services/core-backend/src
MOCK := PYTHONPATH=services/mock-enterprise/src
RUN := .run
USERS ?= 10
DURATION ?= 60

.PHONY: help setup dev stop seed test eval load report demo demo-down logs

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  make %-10s %s\n", $$1, $$2}'

setup: ## Python venv, dependencies, and both web apps
	test -d .venv || python3.12 -m venv .venv
	$(PY) -m pip install -q -r requirements-dev.txt
	cd apps/customer-web && npm install --no-audit --no-fund
	cd apps/admin-portal && npm install --no-audit --no-fund
	test -f .env || cp .env.example .env
	@echo "Next: createdb loan_core; createdb loan_mock; set both URLs in .env; then make dev and make seed"

dev: ## Run locally: mock-enterprise :8100, core-backend :8000, web :5173, admin :5174, Mailpit :8025
	@mkdir -p $(RUN)
	@./scripts/start-mailpit.sh $(RUN)
	$(MOCK) nohup $(PY) -m uvicorn mock_enterprise.main:app_factory --factory --port 8100 > $(RUN)/mock.log 2>&1 &
	$(CORE) nohup $(PY) -m uvicorn core_backend.main:app_factory --factory --port 8000 > $(RUN)/core.log 2>&1 &
	cd apps/customer-web && (nohup npx vite --port 5173 > ../../$(RUN)/web.log 2>&1 < /dev/null &)
	cd apps/admin-portal && (nohup npx vite --port 5174 > ../../$(RUN)/admin.log 2>&1 < /dev/null &)
	@./scripts/wait-healthy.sh
	@echo "Customer web  http://localhost:5173"
	@echo "Admin portal  http://localhost:5174   (ADMIN_USERNAME / ADMIN_PASSWORD from .env)"
	@echo "API docs      http://localhost:8000/docs   mock-enterprise http://localhost:8100/docs"
	@echo "Mailpit       http://localhost:8025"

stop: ## Stop what `make dev` started
	-@pkill -f "mock_enterprise.main:app_factory" || true
	-@pkill -f "core_backend.main:app_factory" || true
	-@pkill -f "vite --port 517" || true
	-@pkill -f "mailpit --smtp" || true

seed: ## Load 50 synthetic borrowers (Priya and Rahul included) into mock-enterprise
	$(CORE) $(PY) -m core_backend.seed

test: ## Unit, safety, runtime and API tests for both services, plus app typechecks (stub LLM, no keys)
	cd services/mock-enterprise && ../../$(PY) -m pytest -q
	cd services/core-backend && ../../$(PY) -m pytest -q
	cd apps/customer-web && npx tsc -b
	cd apps/admin-portal && npx tsc -b

eval: ## Golden journeys 1-10 on chat and voice against the running backend
	$(PY) eval/run.py --seed

load: ## Load test with the stub LLM (USERS=10 DURATION=60)
	$(PY) eval/load/run_load.py --users $(USERS) --duration $(DURATION)

report: ## Run eval and load, and write the results into docs/performance-report.md
	$(PY) eval/run.py --seed --report
	$(PY) eval/load/run_load.py --users $(USERS) --duration $(DURATION) --report

demo: ## Everything in Docker (Postgres, Mailpit, both services, both apps), seeded
	docker compose up --build -d
	@echo "Customer web http://localhost:5173 · Admin http://localhost:5174 · Mailpit http://localhost:8025"

demo-down: ## Stop the Docker demo
	docker compose down

logs: ## Follow backend logs from make dev
	tail -n 50 -f $(RUN)/core.log $(RUN)/mock.log
