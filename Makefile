# BLUEPRINT Makefile. Targets depend on code that is still to be implemented.
COMPOSE ?= docker compose
.PHONY: run up stop down logs seed demo evaluate test test-invariants lint migrate benchmark bench simulate clean

# One command: build, start, seed policies, ingest sample calls, print evaluation summary.
run: up seed demo

up:
	@test -f .env || cp .env.example .env
	$(COMPOSE) up -d --build --wait

stop:
	$(COMPOSE) down

down: stop

logs:
	$(COMPOSE) logs -f api worker

lint:
	# BLUEPRINT: requires ruff (and mypy) to be added to requirements.in, pinned, and configured in pyproject.toml
	$(COMPOSE) exec api sh -c "ruff check src tests && mypy src"

migrate:
	$(COMPOSE) run --rm migrate

seed:
	$(COMPOSE) exec api python scripts/seed_policies.py data/policies.default.json

demo:
	$(COMPOSE) exec api python scripts/demo.py

evaluate:
	$(COMPOSE) exec api python scripts/evaluate_samples.py data/sample_calls.json

test:
	$(COMPOSE) exec api pytest -q tests

test-invariants:
	$(COMPOSE) exec api pytest -q tests -m invariant

benchmark:
	$(COMPOSE) exec api python scripts/benchmark.py --calls 5000 --mode deterministic

bench: benchmark

simulate:
	$(COMPOSE) exec api python scripts/simulate_adversarial.py

clean:
	$(COMPOSE) down -v
