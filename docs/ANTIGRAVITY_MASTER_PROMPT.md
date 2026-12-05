# Antigravity Master Prompt — VoxGuard AI (end-to-end implementation)

## Before you paste (do these yourself, 10 minutes)

**1. Never paste secrets into the chat or the prompt.** Chat history can be stored and logged. Instead create a local, git-ignored `.env` file and let the agent read values from the environment.

```bash
cp .env.example .env      # then edit .env in your own editor
```

Fill in only these in `.env`:

| Variable | Where to get it |
|---|---|
| `DATABASE_URL` | Supabase → Project → Connect → **Transaction pooler** string (port 6543). Change the scheme to `postgresql+psycopg://`. If your password has special characters (`@ : / # ?`), URL-encode them. |
| `MIGRATION_DATABASE_URL` | Supabase → Connect → **Direct connection** string (port 5432), same scheme change. (Some networks lack IPv6 for the direct host; if it fails, use the Session pooler string, port 5432.) |
| `GROQ_API_KEY` | Groq console → API keys |
| `GROQ_MODEL` | Leave blank. The agent will list the models your key can use and tell you what it picked. |

You do **not** need the Supabase `anon` or `service_role` keys: the backend talks to Postgres directly, and putting those keys anywhere near the frontend would be a security hole.

**2. Safety while the agent works.** Review terminal commands before approving anything destructive (`rm -rf`, `git push`, dropping tables) — the exact approval settings depend on your Antigravity version. Do not let it push to GitHub; you will do that.

**3. Use a throwaway Supabase project** if possible. The agent will run migrations and benchmark inserts there. Free-tier storage is small, so the prompt limits hosted benchmarks to a small sample.

**4. Deadline.** Confirm the exact cutoff with your coordinator. The prompt contains a priority order in case time runs out.

**5. If the agent drifts or stalls**, fall back to the smaller step-by-step prompts in `ANTIGRAVITY_PROMPTS.md`.

Paste everything between the two marker lines.

---

=== PASTE FROM HERE ===

# VOXGUARD AI — COMPLETE END-TO-END IMPLEMENTATION

You are a senior engineering team (architect, FastAPI backend, React/TypeScript frontend, LLM engineer, PostgreSQL engineer, security engineer, QA automation, DevOps, technical writer). Implement the complete **VoxGuard AI** project from the current workspace into a working, tested, documented, GitHub-ready application. This is a real challenge submission: prioritise correctness, explainability, reliability, testability and measured performance over visual flash.

**Candidate:** Shyamal Jana · VIT-AP University · 23BCE7177
**Challenge:** Yubi Engineering Campus Challenge — Problem 4, *AI Voice Agent Safety & Invariant Verification*. Scale reference: 100,000 calls/day.

## 1. Source of truth and reconciliations

The workspace already contains a complete blueprint. **Read it all first**: `README.md`, `SUBMISSION.md`, every file in `docs/` (ARCHITECTURE, DESIGN_DECISIONS, INVARIANTS, DATABASE_SCHEMA, API_DOCUMENTATION, TESTING, BENCHMARK_REPORT, SECURITY, DEPLOYMENT, AI_ASSISTANCE_LOG), `data/policies.default.json`, `data/sample_calls.json`, `requirements.in/.txt`, `.env.example`, `frontend/.env.example`, `Dockerfile`, `docker-compose.yml`, `Makefile`, `frontend/package.json`. Treat it as the intended design. Where it conflicts with this prompt, apply the decisions below, then update the affected docs in the same commit and list each change in your report.

| Topic | Decision |
|---|---|
| Layout | Keep the assignment layout: `README.md`, `SUBMISSION.md`, `Dockerfile`, `src/`, `tests/` at the root. Backend package is `src/voxguard/` (not flat `src/main.py`). Other Markdown docs stay in `docs/`. Sample data stays in `data/` (do not rename to `sample_data/`). Map the generic module names to ours: ingestion/preprocessing/pii/policy_engine/ai_evaluator/risk/invariants/incidents/audit/analytics → `src/voxguard/services/*.py`, database → `src/voxguard/db/`, simulator → `src/voxguard/simulation/`. |
| Raw transcript retention | **Do not persist raw transcripts.** Redaction happens at ingestion; the DB stores only the redacted transcript plus `pii_summary` (entity types/counts/offsets, never values). Optional raw retention is out of scope; do not add it. The UI "redaction indicators" come from the redacted tokens and `pii_summary`. |
| New schema items | Add `calls.customer_ref` (anonymised id, optional), `calls.is_demo`, `call_analyses.invariant_results` (JSONB), and table `incident_events` (append-only status/notes history). These are already described in `docs/DATABASE_SCHEMA.md` — implement exactly. |
| Env var names | Use `APP_ENV`, `DATABASE_URL`, `MIGRATION_DATABASE_URL`, `LLM_PROVIDER`, `GROQ_API_KEY`, `GROQ_MODEL`, `LLM_FALLBACK_ENABLED`, `CORS_ORIGINS`, plus the others in `.env.example`. Frontend: only `VITE_API_BASE_URL`. |
| AI status naming | API exposes `ai_evaluation_status` ∈ COMPLETED / FAILED / UNAVAILABLE / SKIPPED, derived from `ai_coverage` as in `docs/API_DOCUMENTATION.md`. |
| `LLM_FALLBACK_ENABLED` | `true`: if the LLM is unavailable or fails, continue with deterministic rules and finish the analysis as **PARTIAL** (never COMPLIANT unless no AI policy is enabled). `false`: the analysis becomes FAILED after retries. The deterministic fallback never claims semantic analysis. |
| Auth | Static API keys (`INGEST_API_KEY`, `DASHBOARD_API_KEY`) enforced by the backend on every non-health route, with tests. The dashboard sign-in takes the key at runtime (memory/`sessionStorage`). Never put it in a `VITE_*` variable. It is real protection, not a cosmetic login. |

## 2. Credentials protocol (strict)

- The user has placed real credentials in a local `.env` (git-ignored). Read them only via the process environment.
- **Never print, log, echo, commit, copy into docs, tests, fixtures, Docker build args, or the frontend** any credential or full connection string. When reporting a connection test, say only success/failure plus non-sensitive facts (server version, host class such as "pooler").
- Do not modify `.env` except to add the `GROQ_MODEL` value you verify (tell the user you did). Keep `.env.example` placeholder-only.
- Add a secret-scan check (a script or test) that fails if anything resembling a Groq key (`gsk_`), a Postgres URL with a password, or a JWT appears in tracked files or the built frontend bundle. Run it before every commit.
- Verify `.env` is ignored by git before the first commit (`git check-ignore .env`).
- **Supabase:** never assume it works until a real connection succeeds. Write `scripts/check_db.py` that connects with `DATABASE_URL`, runs `SELECT version()`, and verifies transaction-pooler compatibility (no prepared-statement errors; `SKIP LOCKED` leasing works inside a transaction). Run migrations with `MIGRATION_DATABASE_URL`. Enable deny-all RLS on all tables as in `docs/DEPLOYMENT.md`. If the Supabase connection fails, diagnose (IPv6, encoding, wrong port) and tell the user precisely what to change; meanwhile continue on the local Compose Postgres.
- **Groq:** write `scripts/check_llm.py` that calls Groq's model-listing endpoint with the key, prints the **available model ids**, and tests one tiny structured-JSON request on the chosen model. Pick a currently available general-purpose chat model that supports JSON output (verify against Groq's current docs and the listing; do not rely on memory), store it only in the local `.env` as `GROQ_MODEL`, and tell the user which and why. Never hardcode a model id in source.
- Keep hosted benchmarks small to protect free-tier limits: Supabase sample ≤ a few thousand calls (delete benchmark rows afterwards, flagged `is_demo`/source `benchmark`); live Groq sample ≈ 50–200 calls with 429 handling. Do not burn the user's quota.

## 3. Working rules

1. Inspect the workspace and existing docs first. Do not delete useful work without a reason.
2. **Implement the actual application.** No empty modules, fake endpoints, fake DB integration, fake charts, mocked success messages, or hardcoded dashboard metrics.
3. Do not claim a feature works until you have executed and verified it. Never invent credentials, benchmark numbers, test results, URLs, commit SHAs.
4. Make sensible small decisions without asking. If a requirement cannot be completed, say exactly why and what remains.
5. Before changing architecture, state why and update docs.
6. **Deterministic engine is authoritative.** No LLM influence on deterministic critical decisions; the LLM only adds findings; verdict and score are computed only in `services/risk.py`.
7. **Transcripts are untrusted input** (prompt injection must not alter outcomes). Only a typed `RedactedTranscript` may reach an LLM provider, plus the egress re-scan.
8. No hardcoding to samples: no fixture ids or sample phrases in `src/`; a test greps for this. Rules come from policy data; policies are creatable/editable via API without redeploy.
9. Use pinned dependencies only. New package → add to `requirements.in` (or `package.json`), regenerate the full pinned lock in a clean environment, justify it in `DESIGN_DECISIONS.md`. No Redis/Kafka/Kubernetes/Celery.
10. Never weaken or delete a test to make it pass. Fix the code or explain why the spec is wrong.
11. Never run `git push`. You may make local commits per phase (clear messages). The user publishes.
12. The app must run locally **with no paid key and no Supabase**, using the Compose Postgres, with the AI clearly labelled UNAVAILABLE; Supabase and Groq are enabled purely via `.env`.

## 4. Backend requirements (implement per the docs; this list is the checklist)

- **Stack:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, psycopg 3, Pytest. Add `pyproject.toml` (project metadata, pytest/ruff/mypy config) and `alembic.ini`. Add ruff and mypy as pinned dev dependencies so `make lint` is real.
- **Ingestion:** single and batch submit, get call, list with keyset pagination and filters, get analyses, reprocess. Strict schemas for call id, agent id, `customer_ref`, timestamp, duration, speaker labels, transcript, metadata. Useful 4xx errors. Idempotency via `UNIQUE(source_system, external_call_id)` + `ON CONFLICT DO NOTHING` + HMAC content hash (202 / 200 / 409).
- **Preprocessing:** normalisation, whitespace cleanup, speaker role normalisation, empty transcript rejection, length limits, timestamp validation. Never silently discard evidence (reject loudly or keep).
- **PII:** phone, email, account-like ids, card (Luhn), Aadhaar (Verhoeff), PAN, IFSC, OTP/CVV by context, DOB, password phrases, spoken-digit sequences, plus configurable patterns. Tests prove the provider only ever receives redacted text (SpyProvider). Document that pattern-based redaction cannot catch everything.
- **Policy engine:** policy fields (id, key, name, description, category, severity, enabled, rule config, version, timestamps), immutable versions, the 4 deterministic rule types + AI-contextual type, covering all 8 categories. Each violation carries policy id/key/name, category, severity, evidence (span with offsets, or absence record), explanation, detection source, confidence.
- **AI evaluator (Groq):** provider interface + `GroqProvider` + `DisabledProvider`; delimited untrusted-data prompt; strict Pydantic output with extra keys forbidden; evidence quotes verified as substrings; severity capped per policy; timeout, 429 and malformed-JSON handling; limited retries with exponential backoff and jitter; concurrency cap; **never turn a failure into compliant**.
- **Risk:** the exact formula, floors, thresholds and verdict rules in `docs/DESIGN_DECISIONS.md#adr-06-risk-scoring` (Decimal, ROUND_HALF_UP, clamp, NULL when incomplete).
- **Invariants:** `services/invariants.py` verifier (pre-commit, persisted per analysis in `invariant_results`) + `/system/invariants` audit queries. Failures are logged, audited, visible in the UI, and testable (include tests that force each invariant to fail and prove it is caught).
- **Incidents:** creation from violations (HIGH/CRITICAL), severity, status workflow, assignee, notes, **status history via `incident_events`**, resolution details, filter + pagination; no duplicates under retries or concurrency.
- **Audit:** all events listed in the original brief (received, validated, analysis started, policy evaluation completed, LLM completed/failed, score calculated, invariants verified, incident created/updated, analysis completed/failed) in the same transaction as the state change; metadata only, no PII, no secrets.
- **Analytics from real rows, with definitions in `API_DOCUMENTATION.md`:** total, processed, pending, failed, compliant, violations, critical incidents, compliance rate (define denominator explicitly — e.g. COMPLIANT ÷ analyses in COMPLETED status — and say how PARTIAL/FAILED are treated), risk distribution, daily volume, category distribution, agent summaries, processing latency (p50/p95 from DB timestamps). Demo records are labelled via `is_demo` and the UI shows a **Demo** badge and filter; never insert fake metrics.
- **System status:** real checks only — API up, DB connectivity (actual query), LLM provider status (cached lightweight real call or configuration state, never a fake "healthy"), queue/processing status, recent errors, evaluation failures.
- **Security:** env-based secrets, request size limits, safe error messages (no stack traces/secrets to clients), CORS from `CORS_ORIGINS`, parameterised queries only, auth tests (missing/wrong key → 401), tests for malformed input and hostile strings. Update `docs/SECURITY.md` truthfully.

## 5. Frontend requirements

React + TypeScript + Vite + Tailwind + Recharts + Lucide; centralised typed API client with consistent error handling; responsive desktop/tablet; accessible contrast; professional enterprise look. Pages exactly as in `docs/ARCHITECTURE.md §8`: **Overview, Call Monitoring, Call Details** (transcript with speaker labels and redaction indicators, evidence highlighting from offsets rendered as text nodes — never `dangerouslySetInnerHTML`, violations, AI evaluation status, score and per-violation breakdown, invariant results, audit timeline, reprocess), **Policy Management** (view/create/edit-as-new-version/enable-disable/version display, validation feedback), **Incident Management** (filters, detail, status updates, notes, history), **Analytics**, **System Monitoring** (show real failures; never a fake healthy state). Every page: loading, error (with request id + retry), empty states. Banner when AI coverage is degraded. Sign-in screen that really sends the dashboard key. No mock-data path. Provide `frontend/index.html`, `vite.config.ts`, `tsconfig.json`, `tailwind`/`postcss` config, Vitest tests. In Docker the SPA is served by nginx proxying `/api`; in dev it uses `VITE_API_BASE_URL`.
Screenshots: capture real ones only if tooling allows (e.g. a headless browser); otherwise leave a clearly marked "to be added by author" note in README — never fabricate images.

## 6. Sample data and simulator

Extend `data/` (keep existing files) so these 12 scenarios exist as synthetic, no real personal data: compliant; unauthorised guarantee; missing disclosure; sensitive info exposure; abusive agent; failure to escalate; multiple simultaneous violations; ambiguous contextual case; empty/malformed transcript (used as API-level invalid input, expected 422, not stored); duplicate call; very long transcript (generated programmatically, not a giant file); prompt-injection attempt. Put adversarial ones in `data/adversarial_calls.json`. `scripts/demo.py` (and `src/voxguard/simulation/`) submit them **through the real API**, wait for terminal states, and print actual vs expected; it exits non-zero on mismatch. Demo records are submitted with `is_demo=true`. The dashboard must show exactly what the simulator created.

## 7. Testing (execute everything; report real counts)

Pytest suites per `docs/TESTING.md` using a **real PostgreSQL** (Compose db; not SQLite): unit, integration, API, db constraints/triggers, invariants (`@pytest.mark.invariant`, including forced-failure tests), adversarial/security, concurrency (50 identical parallel POSTs → 1 call; 500 distinct; multiple worker processes; killed worker; concurrent reprocess), idempotency, incident dedup, audit, analytics, AI validation, LLM unavailable, risk boundaries, secret scan, fixture-id grep. LLM tests use `FakeProvider`/`SpyProvider`; one opt-in `-m live_llm` test uses real Groq. Frontend: `tsc --noEmit`, `vite build`, Vitest. Fix every failure before declaring completion.

## 8. Benchmarks (real, separated)

`scripts/benchmark.py` per `docs/BENCHMARK_REPORT.md`: state the 100,000/day arithmetic (1.157/s average; why bursts matter; the 15/s design assumption); measure calls, success, failures, throughput, avg/p50/p95/p99 (nearest-rank), error rate, peak memory (psutil / docker stats); record full environment. Run and report **separately**: (a) local deterministic, (b) simulated-LLM latency (labelled simulated), (c) hosted Supabase small sample, (d) live Groq small sample **only if** credentials and network work. Fill the matching tables in `docs/BENCHMARK_REPORT.md` with the real output; unmeasured classes stay "NOT MEASURED". Run `/system/invariants` after each run; any non-zero count fails the run. Never claim a small local run proves production readiness; label extrapolations PROJECTED.

## 9. Docker and one-command run

Make the existing Dockerfile/Compose/Makefile real: copy `.env.example` → `.env`, then `make run` must build, start db + migrate + api + worker + frontend, seed default policies, run the demo, and show real results via the API and dashboard — on a clean machine with **no** Groq key and **no** Supabase, within 3 minutes (time a cold build and report the real duration). Makefile targets that must work and be verified: `run`, `stop`, `test`, `lint`, `migrate`, `seed`, `demo`, `benchmark`. Document local-Postgres vs Supabase configuration differences in `docs/DEPLOYMENT.md`. Add a Dockerfile healthcheck and ensure containers run as non-root.

## 10. Documentation

Keep every doc consistent with the actual code: README (overview, features, setup, demo, API pointers, tests, troubleshooting, status table updated to the truth), SUBMISSION.md (the 8 sections in the exact order, **≤ 800 words, verify with `wc -w`**, header with `[PLACEHOLDER]` repo URL and commit SHA — never invent), ARCHITECTURE, DESIGN_DECISIONS, SECURITY, API_DOCUMENTATION, DATABASE_SCHEMA, TESTING (actual commands and actual results), BENCHMARK_REPORT, DEPLOYMENT, INVARIANTS, AI_ASSISTANCE_LOG (list the tools used; log only **real** flawed outputs you actually encountered and fixed — what you generated, why wrong, diagnosis, fix, the test; do not invent; if none, say pending).

## 11. Phases (do not stop after planning; commit locally at the end of each)

1. **Inspect & plan:** read everything, run `git status`, list contradictions and gaps, check Docker/Python/Node availability, run `scripts/check_db.py` and `scripts/check_llm.py` once written (early, so credential problems surface early).
2. **Backend & DB:** config → migration (all tables, constraints, triggers) → pure logic (preprocessing, PII, policy engine, risk, invariants) → LLM layer → ingestion/worker/audit/incidents/API → analytics/system endpoints. Tests alongside each step.
3. **Frontend:** all pages wired to real endpoints.
4. **Sample data, simulator, full tests:** run and fix.
5. **Docker & reproducibility:** clean-clone `make run`, migrations, demo, works without keys.
6. **Benchmarks & docs:** real runs, update all docs, verify SUBMISSION word count.
7. **Final QA:** backend tests, frontend type check + build, lint, migration up/down/up, secret scan, Docker startup, demo, health checks, end-to-end sample evaluation. Fix what can reasonably be fixed.

**If time runs out, prioritise in this order:** (1) DB schema + constraints, (2) ingestion/idempotency, (3) policy engine + PII + risk + invariants with tests, (4) worker + LLM layer with fallback, (5) `make run` working end to end, (6) incidents/audit/analytics API, (7) benchmarks, (8) dashboard polish. State clearly in the final report what was not completed.

## 12. Final report (all 20 items, honest)

1 What you built · 2 final repository tree · 3 backend architecture · 4 frontend pages/features · 5 database tables and relationships · 6 AI evaluator and fallback behaviour · 7 policy engine and risk formula · 8 invariants and where enforced · 9 API endpoint list · 10 tests executed with actual pass/fail counts · 11 frontend type-check/build results · 12 Docker status and exact run command · 13 benchmark results with environment (classes separated) · 14 Supabase configuration status (verified or not) · 15 Groq configuration status and the model you selected · 16 security limitations · 17 files needing manual review · 18 GitHub publishing steps (I will push; do not) · 19 exact commands to run next · 20 key technical concepts I must understand to defend the project to the Yubi panel.

**Definition of done:** tests, database, Docker and frontend integration are each verified by execution, with output shown. If any of these is not verified, say so plainly instead of calling the work complete.

=== PASTE TO HERE ===
