# Submission Header: Problem 4 – AI Voice Agent Safety & Invariant Verification
**Candidate Name:** Shyamal Jana
**Institution & Roll Identifier:** VIT-AP University | 23BCE7177
**GitHub Repository Link:** https://github.com/CaptainShyamal/VoxGuard-AI
**Target Commit Hash:** See final frozen SHA on `main` branch (submitted separately)

## 1. Problem Definition
Autonomous voice agents handle up to 100,000 calls/day (1.157/s uniform average; 2.78/s across an 8-hour business window; 15/s 5× burst design target). Teams must continuously audit transcripts across eight compliance categories—sensitive-data leaks, unauthorized guarantees, misleading claims, missed escalations, unauthorized commitments, context-dependent breaches, missing disclosures, and abuse—with structural guarantees that the auditor never silently drops calls, duplicates records, leaks PII externally, or marks incomplete evaluations compliant. Scope: JSON transcripts, not audio.

## 2. Solution Approach with use case
**Use case:** an analyst reviews flagged calls and tests a rule update.
1. Clients submit via `POST /api/v1/calls` (or `/calls/batch`); VoxGuard normalises Unicode/turns, redacts PII synchronously (`CARD_NUMBER`, `AADHAAR`, `PAN`, `IFSC`, `PHONE`, `EMAIL`, `OTP`, `CVV`, `DOB`, `PASSWORD`, `ACCOUNT_NUMBER`, spoken digits), and inserts call + `PENDING` analysis + job + audit log in one transaction.
2. Workers lease jobs via `SKIP LOCKED`, run deterministic policy versions, and execute chunked contextual evaluation over `RedactedTranscript` via Groq behind an egress PII guard.
3. Code computes score, verdict, invariant verification, incident upsert (`HIGH`/`CRITICAL`), and audit entries.
4. Analysts inspect redline evidence, resolve incidents, edit immutable policy versions, and reprocess calls.

## 3. User Interface Design
React 18, TypeScript, Tailwind, Recharts, and Lucide SPA (`frontend/` served via unprivileged nginx proxying `/api` and `/health`) using `DASHBOARD_API_KEY` sign-in, local IBM Plex fonts, URL-synced filters/Demo toggle, and zero mock data: Overview, Calls, Call Details (text-node transcript, solid redaction chips, inline evidence spans, absence banners, score breakdown, AI/invariant/audit tabs, reprocess), Policies (`/policies/validate`), Incidents (`incident_events` timeline), Analytics (CSV export), and System (health, latency, failures, live `/system/invariants`).

## 4. System Architecture & Technical Approach
Shared backend image (`api` FastAPI + `worker` asyncio pool, SQLAlchemy 2, psycopg 3, Alembic) backed by PostgreSQL 16.6 (or Supabase PostgreSQL 17.12 with deny-all RLS and `prepare_threshold=None`).
**Scoring (`services/risk.py`):** LLM returns findings only and cannot set verdicts or override critical deterministic rules. Per violation `p_i = s_i × w_i × c_i`; noisy-OR `score = round_half_up(100 · (1 − Π(1 − p_i)))` with confirmed floors (`HIGH >= 50`, `CRITICAL >= 75`); levels at 25/50/75. `FAILED` or violation-free `PARTIAL` yields `NULL` score.

## 5. Invariants, Concurrency & Edge Conditions
Ten invariants I1–I10 (`docs/INVARIANTS.md`) enforced in code and PostgreSQL constraints/triggers: `UNIQUE(source_system, external_call_id)` + `ON CONFLICT DO NOTHING` + HMAC hash; `is_critical => rule_type <> 'AI_CONTEXTUAL'`; non-empty SPAN/ABSENCE evidence; `[0, 100]` scores; malformed AI JSON (`extra="forbid"` / missing substring) never `COMPLIANT`; `RedactedTranscript` + egress scan; `COMPLIANT => COMPLETED`; deferred terminal `audit_logs` trigger; append-only `call_analyses`; lease reaper. Verified under 50 parallel duplicate POSTs, 500 distinct POSTs, 4-worker drain, killed workers, concurrent reprocess, and direct SQL breach tests.

## 6. Empirical Benchmarks & Performance Metrics
Measured across four separated classes (`scripts/benchmark.py`, 0 invariant violations across all runs, 12-vCPU WSL2 Docker host):
- **M-LOCAL** (local Postgres, deterministic): `42.54/s` E2E (`69.95/s` ingest) on 1,000 calls (API p95 `325.3 ms`, peak RSS `207.1 MB`); `15/s` burst + 30% duplicates drained `+0.16 s` after final POST (`0.0%` errors).
- **M-MOCK** (250 ms simulated LLM, concurrency 8): `14.71/s` E2E on 200 calls at `15/s` (`p95 317.2 ms`, `+0.32 s` drain).
- **M-HOSTED-DB** (Supabase `ap-southeast-2` pooler `6543` over WAN, deterministic, 100 calls): `2.76/s` ingest / `0.22/s` E2E (`api p95 3.27 s`) due to WAN RTT per ORM query (showing same-region DB/worker co-location requirement).
- **M-LIVE-LLM** (Groq `openai/gpt-oss-120b`, 50 calls at `0.30/s`): 34 `COMPLETED` (LLM avg `1,083.7 ms`, p95 `1,580.5 ms`, `0%` invalid JSON), 16 `PARTIAL` via free-tier HTTP 429, `0` invariant breaches.
- **PROJECTED:** Deterministic ceiling `~1.84M` calls/day (50% util); Little's law (`15 × 1.084s`) needs `~17–24` concurrent LLM slots (~`540k TPM`) for sustained `15/s` live LLM bursts.

## 7. Trade-Off Analysis & Scalability Limits
Postgres `SKIP LOCKED` simplifies transactional enqueue vs Kafka/Celery but caps polling throughput; regex rules/PII favour auditability over recall; ingestion redaction trades CPU for privacy; static keys lack user RBAC. At 10× (`150 calls/s`, ~1M/day), bottlenecks are LLM rate quotas, Postgres write/queue contention, and analytics scans—remediated via message broker, table partitioning/archival, read replicas, deterministic-first triage, and RE2.

## 8. AI Assistance Audit Log
**Tools:** Claude (blueprint/docs), Coding Agent (implementation/tests), Groq `openai/gpt-oss-120b` (runtime inference only).
**Flawed outputs caught & fixed:** (1) `_has_nested_unbounded_quantifier` skipped `]` without checking trailing quantifiers, passing `([a-zA-Z]+)*` until caught by `test_t5_redos_static_screen_rejects_pathological_regexes`; (2) `create_app(settings_override)` failed to override `get_settings`, returning 401 in `test_a02`; (3) Compose `env_file` treated `.env.example` inline `#` comments as literal `GROQ_API_KEY` values (`auth_error` vs `unconfigured`), fixed in `.env.example`/`config.py`. See `docs/AI_ASSISTANCE_LOG.md`.
