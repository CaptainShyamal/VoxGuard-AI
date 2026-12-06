# VoxGuard AI — Testing Strategy & Verification Results

> Status: **Verified by execution** against real Docker Compose PostgreSQL 16.6, live Groq (`openai/gpt-oss-120b`), Vitest/jsdom, and headless Chromium CDP checks.

## 1. Layout and tooling
`pytest` + `pytest-asyncio` against real PostgreSQL (`db` Compose service — **never SQLite**, so `CHECK` constraints, partial unique indexes, `ON CONFLICT DO NOTHING`, triggers, deferred constraint triggers, and `SELECT ... FOR UPDATE SKIP LOCKED` are verified authentically). LLM offline tests use `FakeProvider` and `SpyProvider`; live Groq verification runs via `-m live_llm`. Frontend checks use `tsc --noEmit`, `vite build`, and `vitest run` (`@testing-library/react` + `jsdom`).

Note: Because `tests/conftest.py` resets the test database, `make test` pauses the background Compose `worker` container cleanly before invoking `pytest` so live workers do not race in-test queue assertions.

## 2. Test matrix and observed coverage

| ID | Area | Test location | Outcome |
|---|---|---|---|
| U-01..U-03 | Preprocessing, speaker mapping, limits | `tests/unit/test_preprocessing.py` (4 tests) | Passed |
| U-04..U-05 | PII Luhn/Verhoeff, 13-item corpus, idempotence, custom regex | `tests/unit/test_pii.py` (3 tests) | Passed |
| U-06..U-08 | Deterministic rules, turn windows, dynamic policies, budget | `tests/unit/test_policy_engine.py` (3 tests) | Passed |
| U-09..U-10 | ADR-06 examples A–G (`54, 90, 50, 26, 96, 0, NULL`), 10,000 seeded sets | `tests/unit/test_risk.py` (2 tests) | Passed |
| U-11..U-15 | AI strict schema, quote check, severity cap, 429/timeout/disabled, window chunking | `tests/unit/test_ai_evaluator.py` (10 tests) | Passed |
| A-01..A-04 | API key auth, `APP_ENV=production` guard, 202/200/409/413/422, keyset pagination, incidents/analytics/system | `tests/api/test_api_contracts.py` (3 offline + 1 `-m live_llm`) | Passed |
| D-01..D-04 | Direct SQL CHECK/FK violations, immutability triggers (`TRG_*`), deferred I8 audit trigger, Alembic `upgrade -> downgrade -> upgrade` | `tests/db/test_constraints_and_triggers.py`, `tests/db/test_migrations.py` (3 tests) | Passed |
| I-01..I-10 | Forced invariant breaches, `SpyProvider` PII guard, `LLM_FALLBACK_ENABLED=false`, I9 failure retention | `tests/invariants/test_invariants.py` (5 tests) | Passed |
| C-01..C-05, F-01..F-02 | 50 identical parallel POSTs, 500 distinct parallel POSTs, 4-worker drain, killed worker recovery, concurrent double reprocess, mid-tx failure rollback, dead-lettering | `tests/integration/test_concurrency.py` (6 tests) | Passed |
| E-01, G-01 | Sample/adversarial fixture evaluation + 40 out-of-sample generated calls (`seed=999`) | `tests/integration/test_evaluation_and_generalisation.py` (2 tests) | Passed |
| T1, T5, S-01..S-02, G-01 grep | ReDoS AST screening (`([a-zA-Z]+)*` etc.), prompt injection, no fixture ids in `src/`, secret scan | `tests/adversarial/test_security_and_redos.py` (9 tests) | Passed |
| P-01 | 100-call concurrency smoke & zero invariant violations | `tests/performance/test_smoke.py` (1 test) | Passed |
| Frontend | `TranscriptView` redactions/absence banners/XSS escaping, `ErrorState` request id, degraded-AI banner + Calls filter URL query mapping | `frontend/src/test/dashboard.test.tsx` (3 tests) | Passed |

## 3. Verification commands
```bash
# Backend lint, static types, and test suites (requires db healthy, worker stopped)
docker compose stop worker
docker compose exec -T api sh -c "ruff check src tests scripts && mypy src && pytest -v tests -m 'not live_llm'"
docker compose exec -T api pytest -v tests -m live_llm   # requires GROQ_API_KEY + GROQ_MODEL
docker compose start worker

# Secret scan (tracked repository + built frontend dist bundle)
python scripts/secret_scan.py

# Frontend TypeScript check, production build, and Vitest suite
cd frontend && npm run lint && npm run build && npm test

# End-to-end sample and adversarial verification via live HTTP API
docker compose exec -T api python scripts/demo.py
docker compose exec -T api python scripts/simulate_adversarial.py
```

## 4. Latest recorded execution summary
- Backend (`pytest -v tests -m "not live_llm"`): **51 passed, 1 deselected** (`live_llm`), 0 failed (`ruff check src tests scripts` and `mypy src` passing on 39 files).
- Backend live Groq (`pytest -v tests -m live_llm`): **1 passed, 51 deselected** (`test_live_groq_implicit_guarantee`).
- Demo CLI (`scripts/demo.py`, live Groq `openai/gpt-oss-120b`): **12 passed, 0 failed**, `Invariants all_passed=True`.
- Adversarial CLI (`scripts/simulate_adversarial.py`, live Groq `openai/gpt-oss-120b`): **11 passed, 0 failed**, `invariants=True`.
- Frontend (`tsc --noEmit`, `tsc -b && vite build`, `vitest run`): **3 passed**, 0 TS errors, 0 browser console errors and 0 horizontal page overflows across 9 headless Chromium views at `1440px` and `768px`.
