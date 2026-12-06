# VoxGuard AI

Voice-agent safety and compliance auditing framework — **Yubi Engineering Campus Challenge, Problem 4: AI Voice Agent Safety & Invariant Verification**.
Candidate: Shyamal Jana · VIT-AP University · 23BCE7177

## Implementation status

| Area | Status | Notes |
|---|---|---|
| Architecture, schema, invariants, security, ADRs (`docs/`) | Complete | Reconciled with implemented code and schema |
| Backend (`src/voxguard/`, `migrations/`, `scripts/`) | Implemented & verified | FastAPI, SQLAlchemy 2, Alembic (`20261206_0001`), psycopg 3, `SKIP LOCKED` worker |
| PII redaction, deterministic policy engine, ADR-06 risk scoring, invariant verifier | Implemented & verified | Unit, DB constraint/trigger, invariant, concurrency, and adversarial tests passing |
| Groq contextual evaluation (`GroqProvider` + `DisabledProvider`) | Implemented & verified | Tested with `openai/gpt-oss-120b` (`check_llm.py`, `-m live_llm`) and zero-key `UNAVAILABLE` fallback |
| React + TypeScript compliance dashboard (`frontend/`) | Implemented & verified | 7 operational pages + Sign-in; `tsc`, `vite build`, Vitest, and Chromium visual checks passing |
| Docker & one-command local startup (`Dockerfile`, `docker-compose.yml`, `Makefile`) | Verified | Non-root UIDs (`10001` backend, `101` nginx), healthchecks, clean zero-key cold build < 3 min |
| Supabase compatibility (`DATABASE_URL` pooler `6543`, `MIGRATION_DATABASE_URL` `5432`) | Verified | Migrated/seeded on PostgreSQL 17.12 with deny-all RLS; cleaned up after `M-HOSTED-DB` run |
| Benchmarks (`docs/BENCHMARK_REPORT.md`) | Measured | All 4 classes (`M-LOCAL`, `M-MOCK`, `M-HOSTED-DB`, `M-LIVE-LLM`) reported separately |

## Quick start (zero credentials required)

```bash
cp .env.example .env
make run      # builds images, starts db + migrate + api + worker + frontend, seeds policies, runs 12 demo scenarios
```

On Windows without POSIX `make`, run the Compose commands directly:

```powershell
Copy-Item .env.example .env
docker compose up -d --build --wait
docker compose exec -T api python scripts/seed_policies.py data/policies.default.json
docker compose exec -T api python scripts/demo.py
```

Open the dashboard at `http://localhost:8080` (sign in with `DASHBOARD_API_KEY`, default `change-me-dashboard` in `.env.example`) and the interactive OpenAPI docs at `http://localhost:8000/docs`. With an empty `GROQ_API_KEY`, `GET /api/v1/system/status` reports `llm_status: "unconfigured"`, deterministic policies still run, and calls with enabled AI policies complete safely as **PARTIAL / NEEDS_REVIEW** (never **COMPLIANT**).

### Common commands
- `make up` / `make stop` / `make down` / `make clean`: manage containers and `pgdata` volume
- `make migrate` / `make seed`: apply Alembic migrations and seed `data/policies.default.json`
- `make demo`: run all 12 synthetic demo scenarios via the live HTTP API
- `make evaluate` / `make simulate`: evaluate `data/sample_calls.json` and `data/adversarial_calls.json`
- `make test` / `make test-invariants`: run full pytest suite and invariant markers (automatically pauses background `worker` during execution)
- `make lint`: run `ruff check src tests scripts && mypy src`
- `make benchmark`: run `scripts/benchmark.py --calls 500 --mode deterministic`
- `make secret-scan`: verify no Groq keys, DB passwords, or JWTs appear in tracked files or `frontend/dist`

### Enabling Groq & Supabase (optional via `.env`)
- **Groq:** set `GROQ_API_KEY` in git-ignored `.env`, run `docker compose exec -T api python scripts/check_llm.py` to list models available on your account, and set `GROQ_MODEL` (verified model on this account: `openai/gpt-oss-120b`; `llama-3.3-70b-versatile` was not present in the key's model list).
- **Supabase:** set `DATABASE_URL` (`postgresql+psycopg://...` port `6543` transaction pooler) and `MIGRATION_DATABASE_URL` (port `5432` direct or IPv4 session pooler if your host lacks IPv6), then run `docker compose exec -T api python scripts/check_db.py` and `docker compose run --rm migrate`.

## What it does
Transcripts → validate/normalise → PII redaction at ingestion → idempotent storage (`UNIQUE(source_system, external_call_id)` + HMAC content hash) → `SKIP LOCKED` job leasing → deterministic policy rules (`PATTERN_FORBIDDEN`, `DISCLOSURE_REQUIRED`, `ESCALATION_REQUIRED`, `PII_DISCLOSURE`) → chunked Groq contextual evaluation over redacted turns only (egress-guarded) → bounded noisy-OR risk score & verdict (`risk.py`) → pre-commit invariant checks + DB constraints/triggers → single-transaction incident upsert & immutable audit logs → compliance dashboard.

See [ARCHITECTURE.md](docs/ARCHITECTURE.md) for diagrams and component contracts.

## Dashboard previews (real local data)

![VoxGuard Overview](docs/screenshots/02-overview-1440.png)

![VoxGuard Call Details Signature View](docs/screenshots/04b-call-details-multi-1440.png)

Additional screenshots (`01-signin-1440.png`, `03-calls-1440.png`, `04-call-details-1440.png`, `05-policies-1440.png`, `06-incidents-1440.png`, `07-analytics-1440.png`, `08-system-1440.png`, `09-overview-1024.png`) are stored under [docs/screenshots/](docs/screenshots/).

## Documentation

| Document | Contents |
|---|---|
| [SUBMISSION.md](SUBMISSION.md) | Challenge submission write-up (8 sections, ≤ 800 words) |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, sequence/LLM/state diagrams, frontend spec, capacity model |
| [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md) | ADRs 01–14, risk-score formula, worked examples A–G, dependency additions |
| [docs/INVARIANTS.md](docs/INVARIANTS.md) | Invariants I1–I10: rule, why, enforcement, tests, failure behaviour |
| [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) | 9 tables, enums, CHECK/FK constraints, immutability triggers, RLS, pooling |
| [docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md) | `/api/v1` endpoints, auth key split, metric definitions, error format |
| [docs/TESTING.md](docs/TESTING.md) | Pytest, Vitest, lint, and end-to-end verification matrix |
| [docs/BENCHMARK_REPORT.md](docs/BENCHMARK_REPORT.md) | M-LOCAL, M-MOCK, M-HOSTED-DB, and M-LIVE-LLM results and projections |
| [docs/SECURITY.md](docs/SECURITY.md) | Threat model T1–T13 and explicit residual risks |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Local Docker Compose vs Supabase pooler deployment and scaling |
| [docs/AI_ASSISTANCE_LOG.md](docs/AI_ASSISTANCE_LOG.md) | Tools used and real reviewed AI-generated defects fixed during development |
| [docs/LEARNING_GUIDE.md](docs/LEARNING_GUIDE.md) | System walkthrough, defence Q&A, and glossary |

## Troubleshooting
- **Compose `.env` inline comments:** Docker Compose `env_file:` passes inline `# ...` comments after values as literal text. Keep comments on their own lines (already structured in `.env.example`).
- **Supabase IPv6 unreachable:** If `db.<project-ref>.supabase.co:5432` fails on an IPv4-only network, use Supabase's IPv4 **Session pooler** string (port `5432`) for `MIGRATION_DATABASE_URL` and **Transaction pooler** (port `6543`) for `DATABASE_URL`.
- **Groq free-tier rate limits (`HTTP 429` / `413`):** Oversized transcripts automatically split into overlapping turn windows in `ai_evaluator.py`, and HTTP 429 triggers `Retry-After` backoff before falling back safely to `PARTIAL / NEEDS_REVIEW`.
- **Running `pytest` while Compose `worker` is running:** Always stop `worker` first (`make test` does this automatically) so background workers do not lease test-queued rows mid-test.
