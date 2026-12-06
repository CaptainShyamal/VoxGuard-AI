# VoxGuard AI

**Autonomous Voice-Agent Compliance Auditing & Invariant Verification Platform**  
*Yubi Engineering Campus Challenge — Problem 4: AI Voice Agent Safety & Invariant Verification*

- **Candidate:** Shyamal Jana · VIT-AP University · `23BCE7177`
- **Repository:** https://github.com/CaptainShyamal/VoxGuard-AI
- **Submission Brief (<= 800 words):** [SUBMISSION.md](SUBMISSION.md)

[Architecture](#system-architecture) · [Invariants](#enforced-invariants-i1i10) · [Quick Start](#quick-start-zero-credentials-required) · [Dashboard](#compliance-analyst-dashboard) · [Benchmarks](#empirical-benchmarks) · [Repository Structure](#repository-structure) · [Documentation](#documentation-index)

---

## Executive Summary

Autonomous voice agents handling **100,000 calls/day** (`1.157 calls/s` uniform average, `2.78 calls/s` across an 8-hour business window, `15 calls/s` 5x burst design target) generate transcripts that must be continuously audited without dropping calls, duplicating incidents, leaking PII externally, or silently marking failed/incomplete runs as compliant.

VoxGuard AI separates **untrusted transcript intake**, **synchronous ingestion PII redaction**, **ACID PostgreSQL queueing (`SKIP LOCKED`)**, **deterministic rule enforcement**, **egress-guarded contextual LLM evaluation**, **deterministic risk scoring**, and **database-backed invariant verification (`I1–I10`)** into a unified auditable pipeline.

| Layer | Implementation | Core Responsibility |
|---|---|---|
| **Ingestion & PII Boundary** | FastAPI (`uvicorn`), `services/preprocessing.py`, `services/pii.py`, `services/ingestion.py` | NFKC normalization, canonical turns, synchronous PII token redaction (`[CARD_NUMBER_1]`), single-tx idempotent write (`202` / `200` / `409`) |
| **Async Worker Pool** | `python -m voxguard.worker`, `SELECT ... FOR UPDATE SKIP LOCKED` | Lease-based execution, expired-lease reaper, zombie-worker fencing (`WHERE status = 'RUNNING'`), dead-lettering (`DEAD`) |
| **Hybrid Compliance Engine** | `services/policy_engine.py`, `services/ai_evaluator.py`, `llm/groq_provider.py` | Deterministic rules (`PATTERN_FORBIDDEN`, `DISCLOSURE_REQUIRED`, `ESCALATION_REQUIRED`, `PII_DISCLOSURE`) + chunked Groq (`openai/gpt-oss-120b`) contextual checks |
| **Risk Scoring & Invariants** | `services/risk.py`, `services/invariants.py`, PostgreSQL constraints & triggers | Bounded noisy-OR `[0, 100]` scoring in code, confirmed `HIGH >= 50` / `CRITICAL >= 75` floors, runtime & SQL verification of invariants `I1–I10` |
| **Data & Security Layer** | PostgreSQL `16.6` (local) / Supabase PostgreSQL `17.12` (pooler `6543`, deny-all RLS) | 9 tables across append-only `call_analyses`, immutable `policies` versions, `incidents` workflow, and deferred-trigger `audit_logs` |
| **Compliance Dashboard** | React 18, TypeScript, Vite, Tailwind, Recharts, Lucide behind unprivileged Nginx (`:8080`) | Zero-mock operational console with redline evidence inspection, policy dry-run validation, incident resolution, CSV export, and live invariant audit checks |

---

## System Architecture

![VoxGuard AI System Architecture](docs/assets/system-architecture.jpg)

> Interactive Mermaid component, sequence, LLM evaluation, and state-machine diagrams live in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

### Trust Boundaries & Request-to-Worker Flow

1. **Untrusted Input (`INGEST_API_KEY` vs `DASHBOARD_API_KEY`):**  
   Upstream STT/voice platforms submit JSON transcripts (`1–2000` turns, no audio) to `POST /api/v1/calls` or `/api/v1/calls/batch`. Ingestion and dashboard API keys are scoped separately and verified in constant time.
2. **Ingestion Redaction Boundary (No Raw Transcripts Persisted):**  
   Before any row is written, `preprocessing.py` normalizes Unicode (`NFKC`), strips control characters, and maps speaker aliases (`agent` / `customer` / `system`). `pii.py` synchronously detects and token-redacts sensitive entities—credit/debit cards (Luhn-checked), Aadhaar (Verhoeff-checked), PAN, IFSC, phone numbers, email addresses, OTP/CVV tokens, DOB, passwords, bank account numbers, and spoken digits—storing only typed tokens (`[CARD_NUMBER_1]`) and non-sensitive entity offsets in `pii_summary`.
3. **Internal ACID Intake (`services/ingestion.py`):**  
   A single database transaction executes `INSERT ... ON CONFLICT (source_system, external_call_id) DO NOTHING` paired with an HMAC-SHA256 `content_hash` over the canonical redacted payload (`202 Accepted` on new call, `200 OK` on identical duplicate, `409 Conflict` on altered content for an existing external ID). New calls atomically create `calls`, `call_analyses` (`PENDING`), `processing_jobs` (`QUEUED`), and `audit_logs`.
4. **Deterministic Policy Evaluation (`services/policy_engine.py`):**  
   Workers lease queued jobs using `SELECT ... FOR UPDATE SKIP LOCKED` with `lease_expires_at` and evaluate enabled deterministic policy versions under static ReDoS screening and a per-call execution budget.
5. **Egress PII Guard & External LLM (`services/ai_evaluator.py`, `llm/`):**  
   If `AI_CONTEXTUAL` policies are enabled, transcripts pass through the typed `RedactedTranscript` boundary and a second-pass egress PII re-scan (`EGRESS_BLOCKED` on hit). Oversized transcripts split into overlapping turn windows wrapped inside delimited data blocks, queried against Groq (`openai/gpt-oss-120b`, temperature `0`, JSON mode), validated via strict Pydantic schemas (`extra="forbid"`), and filtered so only findings with verified transcript substrings and capped policy severity survive. When `GROQ_API_KEY` is unconfigured (`DisabledProvider`), timed out, rate-limited (`429`), or outputs invalid JSON, the analysis completes safely as `PARTIAL / NEEDS_REVIEW` (never `COMPLIANT`).
6. **Code-Authority Scoring, Pre-Commit Invariants & Atomic Finalization (`services/risk.py`, `services/invariants.py`):**  
   The LLM returns candidate findings only—it can never set verdicts or override deterministic critical violations. Scoring is computed deterministically:
   ```text
   p_i   = severity_value(s_i) * category_weight(c_i) * confidence_i
   score = round_half_up(100 * (1 - prod_i(1 - p_i)))   # clamped to [0, 100]
   ```
   Confirmed violations enforce score floors (`HIGH >= 50`, `CRITICAL >= 75`); `FAILED` or violation-free `PARTIAL` analyses store `risk_score = NULL`. Before committing, `invariants.py` verifies `I1–I10`, and one guarded transaction (`WHERE status = 'RUNNING'`) inserts `violations`, updates `call_analyses` and `calls.current_analysis_id`, upserts `incidents` (`HIGH`/`CRITICAL` `NON_COMPLIANT`) + `incident_events`, appends `audit_logs`, and sets `processing_jobs` to `SUCCEEDED`.

---

## Enforced Invariants (`I1–I10`)

VoxGuard AI checks runtime invariants before commit and backs them with PostgreSQL constraints/triggers so buggy code or concurrent failures cannot corrupt audit records (see [docs/INVARIANTS.md](docs/INVARIANTS.md)):

| ID | Guarantee | Layered Enforcement (Code + PostgreSQL Backstop) |
|---|---|---|
| **I1** | Duplicate submissions create zero duplicate calls or incidents | `UNIQUE(source_system, external_call_id)`, `ON CONFLICT DO NOTHING`, HMAC `content_hash`, `UNIQUE(incidents.call_id)`, `UNIQUE(processing_jobs.analysis_id)` |
| **I2** | Critical deterministic breaches never become `COMPLIANT` | Code floors in `risk.py`, `CHECK (is_critical => rule_type <> 'AI_CONTEXTUAL')`, invariant verifier |
| **I3** | Every violation carries traceable evidence | Structural span/absence records, AI substring check, DB `CHECK` on `SPAN` offsets / `ABSENCE` details |
| **I4** | Risk scores remain within `NULL` or `[0, 100]` | Clamping in `risk.py`, `CHECK (risk_score BETWEEN 0 AND 100)`, `chk_score_level_pair` |
| **I5** | Malformed or missing AI JSON never yields `COMPLIANT` | Strict `extra="forbid"` schemas, `ai_coverage` states (`INVALID_OUTPUT`, `TIMEOUT`, `UNAVAILABLE`), `chk_compliant_only_if_completed` |
| **I6** | PII is redacted before external LLM egress | Ingestion redaction, `RedactedTranscript` type guard, second-pass egress scanner (`EGRESS_BLOCKED`) |
| **I7** | Incomplete or failed runs never appear compliant | `COMPLIANT => status = 'COMPLETED'`, `chk_failed_not_scored`, `chk_nonterminal_no_verdict` |
| **I8** | Every terminal analysis has >= 1 audit entry | Audit insert in finalization TX + deferred PostgreSQL constraint trigger at `COMMIT` |
| **I9** | Reprocessing never mutates prior results or incident state | Append-only `call_analyses` (`UNIQUE(call_id, analysis_version)`), immutability triggers, failed reprocess preserves `current_analysis_id` |
| **I10** | Parallel ingestion & multi-worker execution stay consistent | `SKIP LOCKED` leasing, expired-lease reaper, `WHERE status = 'RUNNING'` finalization fence, live `/api/v1/system/invariants` audit queries |

---

## Quick Start (Zero Credentials Required)

Everything runs locally with PostgreSQL 16.6, FastAPI, worker pool, and React frontend without external API keys. With an empty `GROQ_API_KEY`, deterministic policies evaluate immediately while contextual AI policies safely mark `PARTIAL / NEEDS_REVIEW`.

### Linux / macOS (`make`)

```bash
cp .env.example .env
make run      # builds images, starts db + migrate + api + worker + frontend, seeds 11 policies, runs 12 demo scenarios
```

### Windows PowerShell (`docker compose`)

```powershell
Copy-Item .env.example .env
docker compose up -d --build --wait
docker compose exec -T api python scripts/seed_policies.py data/policies.default.json
docker compose exec -T api python scripts/demo.py
```

### Local Endpoints

| Endpoint | URL | Auth / Notes |
|---|---|---|
| **Compliance Dashboard (Docker Nginx)** | http://localhost:8080 | Use `DASHBOARD_API_KEY` (`.env.example` default: `change-me-dashboard`, available via **Sign in with local default** in dev mode) |
| **Frontend Dev Server (Vite HMR)** | http://localhost:5173 | Run `cd frontend && npm run dev` while `api` runs on `:8000` |
| **OpenAPI / Swagger UI** | http://localhost:8000/docs | Interactive FastAPI schema explorer |
| **Liveness & Readiness Probes** | http://localhost:8000/health/live · `/health/ready` | Unauthenticated health & Alembic-head check |

### Enabling Groq LLM & Managed Supabase (Optional via `.env`)

- **Groq Contextual Evaluation:** Add `GROQ_API_KEY` in `.env` (git-ignored), inspect account-accessible models via `docker compose exec -T api python scripts/check_llm.py`, and set `GROQ_MODEL` (verified live model: `openai/gpt-oss-120b`).
- **Supabase PostgreSQL:** Set `DATABASE_URL` (`postgresql+psycopg://...` port `6543` transaction pooler with `prepare_threshold=None`) and `MIGRATION_DATABASE_URL` (port `5432` direct or IPv4 Session pooler), then run `docker compose exec -T api python scripts/check_db.py` and `docker compose run --rm migrate`. Migrations enable deny-all Row Level Security (`RLS`) across all application tables.

---

## Compliance Analyst Dashboard

Built with React 18, TypeScript, Tailwind CSS, Recharts, and Lucide (`frontend/`), bundled with local IBM Plex fonts and zero fallback mock data paths. When `COMPLETED == 0`, compliance metrics intentionally display **Not scored** rather than guessing or counting `PARTIAL`/`FAILED` analyses as compliant.

| Page (`frontend/src/pages/`) | Operational Purpose |
|---|---|
| `SignInPage.tsx` | `DASHBOARD_API_KEY` auth with visibility toggle and `.env.example` local-evaluation quick sign-in |
| `OverviewPage.tsx` | KPI summary band, time-series compliance trends, category breakdown, and degraded-AI alert banner |
| `CallsPage.tsx` | Cursor-paginated transcript queue with URL-synced filters (`verdict`, `risk_level`, `status`, `needs_attention`, `is_demo`) |
| `CallDetailsPage.tsx` | Text-node transcript viewer (XSS-safe), solid PII token chips, inline span markers, absence banners, per-violation noisy-OR score breakdown, audit trail, and call reprocess trigger |
| `PoliciesPage.tsx` | Category/rule filters, dry-run validation (`POST /api/v1/policies/validate`), and immutable policy versioning |
| `IncidentsPage.tsx` | `HIGH` / `CRITICAL` incident lifecycle (`OPEN -> INVESTIGATING -> RESOLVED / FALSE_POSITIVE`) and timestamped `incident_events` |
| `AnalyticsPage.tsx` | Category risk heat/distribution charts, top-risk agents, and sanitized CSV export |
| `SystemPage.tsx` | Queue depth, latency `p50`/`p95`, recent failures, LLM health state, and one-click `/api/v1/system/invariants` verification |

<details>
<summary>Dashboard UI Previews (Real Local PostgreSQL + Groq Data)</summary>

![VoxGuard Sign-In](docs/screenshots/01-signin-1440.png)

![VoxGuard Overview](docs/screenshots/02-overview-1440.png)

![VoxGuard Call Details — Multi-Violation Evidence](docs/screenshots/04b-call-details-multi-1440.png)

![VoxGuard System & Live Invariants](docs/screenshots/08-system-1440.png)

Additional desktop and mobile captures (`03-calls-1440.png`, `04-call-details-1440.png`, `05-policies-1440.png`, `06-incidents-1440.png`, `07-analytics-1440.png`, `09-overview-1024.png`) are stored under [docs/screenshots/](docs/screenshots/).

</details>

---

## API Surface (`/api/v1`)

All JSON endpoints enforce `X-API-Key` authentication (`INGEST_API_KEY` for submission routes, `DASHBOARD_API_KEY` for operator routes), return `X-Request-ID`, and use structured error envelopes (`code`, `message`, `details`, `request_id`). Full contracts live in [docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md).

- **Calls & Reprocessing:** `POST /calls` (`202` / `200` / `409`), `POST /calls/batch` (up to 100 per-item transactions), `GET /calls` (keyset pagination), `GET /calls/{call_id}`, `GET /calls/{call_id}/analyses`, `POST /calls/{call_id}/reprocess`
- **Policies & Dry-Run:** `GET /policies`, `GET /policies/{policy_key}`, `POST /policies`, `POST /policies/{policy_key}/versions`, `PATCH /policies/{policy_id}`, `POST /policies/validate`
- **Violations & Incidents:** `GET /violations`, `GET /incidents`, `GET /incidents/{id}`, `POST /incidents/{id}/notes`, `PATCH /incidents/{id}`
- **Analytics & System Health:** `GET /analytics/summary`, `/analytics/timeseries`, `/analytics/by-category`, `/analytics/risk-distribution`, `/analytics/agents`, `/analytics/export?format=csv`, `GET /system/status`, `GET /system/invariants`, `GET /audit-logs`, `GET /health/live`, `GET /health/ready`

---

## Empirical Benchmarks

Measured strictly in four isolated environments using `scripts/benchmark.py` (seeded deterministic synthetic calls via `simulation/generators.py`, `0` invariant violations across all runs, `12 vCPU` Docker WSL2 host). Full telemetry and methodology are recorded in [docs/BENCHMARK_REPORT.md](docs/BENCHMARK_REPORT.md).

| Class | Configuration & Workload | Throughput (Ingest / E2E) | Latency (API / E2E) | Key Outcome & Invariants |
|---|---|---|---|---|
| **M-LOCAL** *(1,000 calls)* | Local PostgreSQL `16.6`, concurrency `8`, `LLM_PROVIDER=disabled` | **69.95** ingest / **42.54** E2E calls/s | API p95 **325.3 ms** · RSS **207.1 MB** | `0.0%` errors · **0 invariant violations** |
| **M-LOCAL Burst** *(300 calls)* | `15 calls/s` target + 30% duplicates (`213` unique, `87` HTTP 200 dup) | **15.04** ingest / **10.59** unique E2E calls/s | API p95 **28.8 ms** · E2E p95 **236.5 ms** | Drained **+0.16 s** after final POST · `0` errors |
| **M-MOCK** *(200 calls)* | Simulated `250 ms` LLM latency, `LLM_MAX_CONCURRENCY=8`, `15 calls/s` burst | **15.06** ingest / **14.71** E2E calls/s | E2E p50 **291.1 ms** / p95 **317.2 ms** | `200 COMPLETED`, drained **+0.32 s** · `0` breaches |
| **M-HOSTED-DB** *(100 calls)* | Managed Supabase PostgreSQL `17.12` (`ap-southeast-2` pooler `6543` over WAN) | **2.76** ingest / **0.22** E2E calls/s | API p95 **3,268.8 ms** | Quantifies ~200 ms WAN RTT amplification per ORM query; motivates same-region DB/worker co-location |
| **M-LIVE-LLM** *(50 calls)* | Live Groq `openai/gpt-oss-120b` (`0.30 calls/s`, free tier) | `34 COMPLETED`, `16 PARTIAL` (429 limit) | LLM avg **1,083.7 ms** / p95 **1,580.5 ms** | **`0.0%` invalid JSON**, safe `PARTIAL` degradation · **0 invariant violations** |

- **Projected Capacity (`PROJECTED`):** Deterministic ceiling `~1.84M` calls/day (`50%` utilization of `42.54 calls/s`). Sustaining live LLM at `15 calls/s` (`15 * 1.084 s`) requires `~17–24` concurrent LLM slots (`~540k TPM`); scaling to `10x` (`150 calls/s`, ~`1M`/day) shifts the bottleneck to queue broker handoff, table partitioning, read replicas, deterministic-first triage, and paid high-TPM endpoints.

---

## Development, Testing & Operations

### Make & CLI Commands

| Command | Action |
|---|---|
| `make run` | Build images, start containers, apply migrations, seed `data/policies.default.json`, ingest 12 synthetic demo scenarios |
| `make evaluate` / `make simulate` | Evaluate `data/sample_calls.json` and `data/adversarial_calls.json` against running API + worker |
| `make test` | Pause `worker` container and execute full `pytest` suite (`-m "not live_llm"`) |
| `make test-invariants` | Run `@pytest.mark.invariant` verification matrix (`I1–I10`, triggers, constraints, concurrency) |
| `make lint` | Run `ruff check src tests scripts` and strict `mypy src` |
| `make benchmark` | Run `scripts/benchmark.py --calls 500 --mode deterministic` |
| `make secret-scan` | Run `scripts/secret_scan.py` to confirm zero API keys, DB credentials, or JWTs in repo or `frontend/dist` |

### Frontend Checks (`frontend/`)

```bash
cd frontend
npm run lint     # tsc --noEmit
npm run build    # tsc -b && vite build
npm test         # vitest run (Component, XSS escaping, degraded banner, sign-in flow tests)
```

---

## Repository Structure

```text
.
├── .env.example                 # Template configuration (zero real secrets)
├── Dockerfile                   # Multi-stage non-root backend image (Python 3.12, UID 10001)
├── docker-compose.yml           # Postgres 16.6, Alembic migrate, FastAPI api, worker, Nginx frontend
├── Makefile                     # Single-command lifecycle, tests, benchmarks, secret scan
├── pyproject.toml               # Python project metadata, pytest markers, ruff & mypy config
├── requirements.txt             # Pinned backend Python dependencies
├── SUBMISSION.md                # 8-section Yubi Challenge deliverable (<= 800 words)
│
├── data/
│   ├── policies.default.json    # Default deterministic & AI compliance rules + scoring profile
│   ├── sample_calls.json        # Synthetic compliance corpus
│   └── adversarial_calls.json   # Prompt-injection, PII, spoken-digit, and escalation fixtures
│
├── migrations/
│   ├── env.py                   # Alembic environment (uses MIGRATION_DATABASE_URL / DATABASE_URL)
│   └── versions/
│       └── 20261206_0001_initial_schema.py  # 9 tables, constraints, immutability & audit triggers, RLS
│
├── src/voxguard/
│   ├── config.py                # Env settings & production weak-key guards
│   ├── main.py                  # FastAPI lifespan & router setup
│   ├── worker.py                # Async SKIP LOCKED worker pool & lease reaper
│   ├── api/                     # Auth deps, error mapping, /calls /policies /violations /incidents /analytics /system routes
│   ├── db/                      # SQLAlchemy 2 ORM models & pooled session engine (psycopg 3)
│   ├── llm/                     # Base protocol, DisabledProvider, GroqProvider, injection-hardened prompts
│   ├── schemas/                 # Strict Pydantic request/response/LLM output models
│   ├── services/                # preprocessing, pii, ingestion, policy_engine, ai_evaluator, risk, invariants, incidents, audit, analytics
│   └── simulation/              # Seeded synthetic & adversarial call generators
│
├── frontend/
│   ├── Dockerfile               # Node 22 build + unprivileged Nginx 1.27 Alpine (UID 101)
│   ├── nginx.conf               # Reverse proxy (/api & /health -> api:8000) & SPA fallback
│   ├── tailwind.config.ts       # Design tokens mapped from CSS variables
│   └── src/
│       ├── api/                 # Typed fetch client & API schemas
│       ├── auth/                # DASHBOARD_API_KEY session state
│       ├── components/          # AppShell, TranscriptView, Redaction, EvidenceMarker, DataTable, FilterBar, Badges
│       ├── pages/               # SignIn, Overview, Calls, CallDetails, Policies, Incidents, Analytics, System
│       └── test/                # Vitest + Testing Library suite
│
├── scripts/                     # seed_policies, demo, evaluate_samples, simulate_adversarial, benchmark, check_db, check_llm, secret_scan
├── tests/                       # unit/, db/, api/, integration/, invariants/, adversarial/, performance/ + conftest.py
└── docs/
    ├── assets/system-architecture.jpg
    ├── screenshots/             # UI visual verification screenshots
    └── *.md                     # Full architectural, schema, security, test, benchmark & defence docs
```

---

## Documentation Index

| Document | Contents |
|---|---|
| [SUBMISSION.md](SUBMISSION.md) | Condensed 8-section Yubi Campus Challenge submission (<= 800 words) |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Component matrix, Mermaid sequence/LLM/state diagrams, capacity arithmetic |
| [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md) | ADRs `01–14`, noisy-OR scoring math, worked scoring examples `A–G` |
| [docs/INVARIANTS.md](docs/INVARIANTS.md) | Detailed enforcement, tests, and failure behavior for `I1–I10` |
| [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) | All 9 PostgreSQL tables, enums, constraints, immutability triggers, RLS, pooling |
| [docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md) | Full `/api/v1` contract, auth split, metric definitions, error taxonomy |
| [docs/BENCHMARK_REPORT.md](docs/BENCHMARK_REPORT.md) | `M-LOCAL`, `M-MOCK`, `M-HOSTED-DB`, `M-LIVE-LLM`, and `PROJECTED` scaling calculations |
| [docs/TESTING.md](docs/TESTING.md) | Offline unit, DB trigger/migration, API, concurrency, adversarial, and live-LLM matrices |
| [docs/SECURITY.md](docs/SECURITY.md) | Threat model (`T1–T13`), prompt-injection defenses, explicit residual risks |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Local Docker Compose vs managed Supabase pooler & `10x` scaling architecture |
| [docs/AI_ASSISTANCE_LOG.md](docs/AI_ASSISTANCE_LOG.md) | Tool attribution and defects caught via review/tests during development |
| [docs/LEARNING_GUIDE.md](docs/LEARNING_GUIDE.md) | Engineering walkthrough, live defense Q&A prep, and glossary |

---

## Troubleshooting

- **Compose `.env` inline comments:** Docker Compose `env_file:` passes inline `#` comments verbatim into environment variables. Keep comments on standalone lines (structured correctly in `.env.example`).
- **Supabase IPv6 connectivity:** If direct `db.<project-ref>.supabase.co:5432` is unreachable on an IPv4-only network, configure Supabase's IPv4 **Session pooler** (`5432`) for `MIGRATION_DATABASE_URL` and **Transaction pooler** (`6543`) for `DATABASE_URL`.
- **Groq free-tier rate limits (`HTTP 429` / `413`):** Oversized transcripts automatically split into overlapping turn windows in `ai_evaluator.py`, and `429` triggers `Retry-After` backoff before degrading cleanly to `PARTIAL / NEEDS_REVIEW`.
- **Running `pytest` alongside Compose:** Always stop the background `worker` container first (`make test` automates this) so it does not lease test-queued rows mid-run.
