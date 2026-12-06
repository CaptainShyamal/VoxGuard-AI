COMPOSE ?= docker compose
.PHONY: run up stop down logs seed demo evaluate test test-invariants lint migrate benchmark bench simulate secret-scan clean

# One command: build, start, seed policies, run demo scenarios, print summary.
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
	$(COMPOSE) exec -T api sh -c "ruff check src tests scripts && mypy src"

migrate:
	$(COMPOSE) run --rm migrate

seed:
	$(COMPOSE) exec -T api python scripts/seed_policies.py data/policies.default.json

demo:
	$(COMPOSE) exec -T api python scripts/demo.py

evaluate:
	$(COMPOSE) exec -T api python scripts/evaluate_samples.py data/sample_calls.json

test:
	$(COMPOSE) stop worker
	$(COMPOSE) exec -T api pytest -q tests -m "not live_llm"; rc=$$?; $(COMPOSE) start worker; exit $$rc

test-invariants:
	$(COMPOSE) stop worker
	$(COMPOSE) exec -T api pytest -q tests -m "invariant and not live_llm"; rc=$$?; $(COMPOSE) start worker; exit $$rc

benchmark:
	$(COMPOSE) exec -T api python scripts/benchmark.py --calls 500 --mode deterministic

bench: benchmark

simulate:
	$(COMPOSE) exec -T api python scripts/simulate_adversarial.py

secret-scan:
	$(COMPOSE) exec -T api python scripts/secret_scan.py

clean:
	$(COMPOSE) down -v
