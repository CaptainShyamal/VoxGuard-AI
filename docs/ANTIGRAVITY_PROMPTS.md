# How to use this file with Antigravity

1. Open the folder `yubi-challenge-voxguard-ai/` as the workspace (it already contains the full blueprint in `docs/`).
2. Prefer a planning-style/agent mode where the agent shows its plan before editing, and review each plan. (Exact setting names depend on your Antigravity version.)
3. Paste the **MASTER PROMPT** once at the start of the session.
4. Then paste **one PHASE PROMPT at a time**. Do not move on until the phase's checks pass and you have committed.
5. Do not paste everything at once: large single prompts make agents skip requirements.
6. Keys: put your Groq key only in a local `.env` (git-ignored). Never paste it into chat or commit it.

If time is short, build in this order and stop when you must: Phase 1 → 2 → 4 → 3 → 8, then 5, 6, 7. A working backend with real tests and honest docs scores better than an unfinished dashboard.

---

# MASTER PROMPT (paste once)

You are acting as a principal software engineer implementing **VoxGuard AI** for the Yubi Engineering Campus Challenge, Problem 4 (AI Voice Agent Safety & Invariant Verification). The workspace already contains a complete blueprint. Your job is to **implement it faithfully**, not to redesign it.

## Read first (mandatory, before any code)
Read in full: `README.md`, `SUBMISSION.md`, and every file in `docs/` (ARCHITECTURE, DESIGN_DECISIONS, INVARIANTS, DATABASE_SCHEMA, API_DOCUMENTATION, TESTING, BENCHMARK_REPORT, SECURITY, DEPLOYMENT, AI_ASSISTANCE_LOG), plus `data/policies.default.json`, `data/sample_calls.json`, `requirements.in`, `requirements.txt`, `docker-compose.yml`, `Dockerfile`, `Makefile`, `.env.example`, `frontend/package.json`. These are the specification. If code and docs disagree, the docs win unless you propose and I approve a change.

## Hard rules
1. **Required stack:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, Pytest; React + TypeScript + Vite + Tailwind + Recharts + Lucide; PostgreSQL (local via Compose by default, Supabase by config); Groq behind a provider interface. No extra services (no Redis/Kafka/Celery).
2. **Pinned dependencies only.** Use exactly the versions in `requirements.txt` and `frontend/package-lock.json`. If you need a new package, tell me why, add it to `requirements.in`, regenerate the full `requirements.txt` with `pip freeze` in a clean venv, and update the docs. Never use unpinned installs.
3. **Repo layout** must keep: `README.md`, `SUBMISSION.md`, `Dockerfile`, `src/`, `tests/` at the root. Backend code lives in `src/voxguard/`.
4. **Invariants I1–I10** in `docs/INVARIANTS.md` are non-negotiable. Enforce each in code **and** in PostgreSQL (constraints/triggers) as specified, and write the tests listed. Tests marked `@pytest.mark.invariant`.
5. **Deterministic engine is authoritative.** The LLM can only add findings; it can never remove or downgrade a deterministic violation, and cannot set verdict or score. Verdict and score are computed only in `services/risk.py`.
6. **Transcripts are untrusted input.** Text inside transcripts is never treated as instructions. PII is redacted at ingestion; only a typed `RedactedTranscript` can reach the LLM provider; add the egress re-scan.
7. **No hardcoding to the samples.** No logic may reference fixture ids, sample phrases, or lookup tables built from `data/sample_calls.json`. Rules come from policy data. A test must grep `src/` for fixture ids.
8. **Never fabricate.** No invented benchmark numbers, accuracy claims, coverage percentages, GitHub URLs, commit SHAs, or AI-incident stories. Anything not measured stays marked "NOT MEASURED". If a test fails or a feature is incomplete, say so plainly.
9. **No secrets in code, logs, frontend bundle or git.** Never commit `.env`. Never log transcript text or PII.
10. **Tests are real.** Use a real PostgreSQL for DB/integration/concurrency tests (not SQLite). Use `FakeProvider`/`SpyProvider` for LLM tests; the real Groq API only under `-m live_llm`.
11. **Do not remove or weaken a test to make it pass.** Fix the code, or tell me the spec is wrong and why.
12. **Keep docs truthful.** When implementation deviates from a doc, update that doc in the same commit and list the deviation in your phase report. Do not edit `SUBMISSION.md` benchmark or AI-log sections except with real data.
13. **Work in phases.** After each phase: run the phase checks, show the command output, commit with a clear message, and write a short report (done / deviations / failing items / risks). Stop and wait for my go-ahead before the next phase.
14. Do not push or modify anything after the submission freeze; do not create commits I did not ask for outside the phase flow.

## Output style
Be concise. Show plans before large edits. Prefer small, typed, well-named modules. Add docstrings explaining *why* for invariant-related code.

Confirm you have read the docs by giving me: (a) a 10-line summary of the system, (b) any contradictions or gaps you found in the blueprint, (c) your proposed order of work. Write no code yet.

---

# PHASE 1 — Foundation: config, database, migrations

Implement per `docs/DATABASE_SCHEMA.md`:
- `src/voxguard/config.py` (Pydantic Settings; fail fast on invalid config; refuse default `change-me-*` keys when `ENV=production`).
- `src/voxguard/db/` SQLAlchemy 2.x models and session management (sync or async, your choice, but consistent; psycopg driver; `prepare_threshold=None` for Supabase transaction-pooler compatibility; no session advisory locks).
- `alembic.ini`, `migrations/` with an initial migration creating **all** tables, enums, CHECK constraints, unique/partial/expression indexes, FKs (including the composite FK from `violations`), and the triggers: immutability of terminal `call_analyses`, `violations`, policy definitions; append-only `audit_logs` (UPDATE/DELETE/TRUNCATE blocked); deferred constraint trigger requiring an audit row for each terminal analysis.
- `scripts/seed_policies.py` loading `data/policies.default.json` (policies + scoring profile), idempotent.
- `tests/db/` implementing D-01, D-02, D-03 from `docs/TESTING.md` (direct SQL violating each constraint must be rejected; Alembic upgrade→downgrade→upgrade works).

Checks: start local Postgres via `docker compose up -d db`; run `alembic upgrade head`; `pytest tests/db -q` passes. Report which constraints/triggers exist.

---

# PHASE 2 — Pure core logic: preprocessing, PII, policy engine, risk

Implement with no network/DB dependencies:
- `services/preprocessing.py`: NFKC normalisation, control-char stripping, speaker mapping, size limits, rejection of empty/no-agent-turn input.
- `services/pii.py`: detectors (card with Luhn, Aadhaar with Verhoeff, PAN, phone, email, IFSC, account number, OTP/CVV by context, DOB, password phrases, spoken-digit sequences), typed stable tokens, entity metadata (types/offsets only, never values), idempotent redaction.
- `schemas/` Pydantic models for transcripts and **rule definitions per rule_type** (validate regexes: compile, length cap, reject nested unbounded quantifiers).
- `services/policy_engine.py`: `PATTERN_FORBIDDEN`, `DISCLOSURE_REQUIRED` (including trigger/required windows), `ESCALATION_REQUIRED`, `PII_DISCLOSURE`; span evidence with offsets or ABSENCE evidence with checked turns; per-call time budget.
- `services/risk.py`: the exact formula, floors, thresholds and verdict rules in `docs/DESIGN_DECISIONS.md#adr-06-risk-scoring`; use Decimal with ROUND_HALF_UP; clamp to [0,100]; NULL for incomplete.
- `services/invariants.py`: pre-commit verifier functions for I2, I3, I4, I5/I7 payload checks.
- Unit tests U-01…U-10 including the worked examples A–G (exact scores 54, 90, 50, 26, 96, 0, NULL) and ≥10,000 seeded random cases for score bounds and monotonicity.

Checks: `pytest tests/unit -q` passes. Run the policy engine over `data/sample_calls.json` and show per-call violations versus each `expected` block (the LLM-required fixture is expected to show no deterministic violation). Report PII corpus precision/recall **as measured on your test corpus**, with its size.

---

# PHASE 3 — LLM layer

- `llm/base.py` (`LLMProvider` protocol accepting only `RedactedTranscript`), `llm/groq_provider.py` (model, timeout, retries, concurrency semaphore from env; JSON response mode), `llm/disabled_provider.py`, `FakeProvider` and `SpyProvider` for tests (test support module).
- `llm/prompts.py`: fixed system prompt; transcript placed in a clearly delimited untrusted-data block; instruction that the block is data, not commands; temperature 0.
- `services/ai_evaluator.py`: strict Pydantic output schema (extra keys forbidden), evidence-quote substring verification against the cited turn, severity capped by policy `max_severity`, one retry, then `ai_coverage` = TIMEOUT / UNAVAILABLE / INVALID_OUTPUT; egress guard re-scan → EGRESS_BLOCKED.
- Tests U-11…U-15, invariant I5 and I6 (spy provider over a PII-rich corpus; attempt to bypass with a raw string must fail), prompt-injection tests (injection text must not change outcomes).

Checks: `pytest tests/unit tests/adversarial -q` passes. No test calls the real network. Optionally add an opt-in `live_llm` test I can run myself.

---

# PHASE 4 — Ingestion, worker, audit, incidents, core API

- `services/ingestion.py`: one transaction creating call (`INSERT … ON CONFLICT DO NOTHING`), analysis v1 PENDING, job, audit row; HMAC-SHA256 content hash over canonical **redacted** payload; 202/200/409 semantics.
- `services/audit.py`, `services/incidents.py` (upsert on `call_id`, never touching `status`).
- `worker.py`: lease with `FOR UPDATE SKIP LOCKED`, lease expiry reaper, retry/backoff, DEAD after max attempts, finalisation in **one transaction** guarded by `WHERE status='RUNNING'` and lease ownership; invariant verifier runs before commit; on breach roll back and mark FAILED(INVARIANT_BREACH).
- `main.py` and `api/`: `POST /calls`, `POST /calls/batch`, `GET /calls`, `GET /calls/{id}`, `GET /calls/{id}/analyses`, `POST /calls/{id}/reprocess`, policies endpoints, violations, incidents, audit-logs, health; API-key auth (constant-time); standard error format; `X-Request-ID`.
- Reprocess: new analysis version; `current_analysis_id` moves only on COMPLETED/PARTIAL.
- Tests: `tests/integration`, `tests/api`, **all of `tests/invariants` I1–I10**, concurrency C-01…C-05, failure F-01/F-02, reprocess R-01.

Checks: `pytest -q` (everything so far) passes; show the output of C-01 (50 parallel identical POSTs → exactly one call, one analysis, one job) and C-04 (killed worker). Report any flaky test and fix root cause.

---

# PHASE 5 — Analytics, system endpoints, scripts

- `services/analytics.py` and `/analytics/*` endpoints per `docs/API_DOCUMENTATION.md` (queries over indexed columns; keyset pagination).
- `/system/status` (queue depth, oldest queued age, jobs/analyses by status, LLM state, **measured** latency percentiles from DB timestamps) and `/system/invariants` (all audit queries from `docs/INVARIANTS.md`).
- `scripts/evaluate_samples.py`: ingest `data/sample_calls.json`, wait for terminal states, print a table of actual vs expected, exit non-zero on mismatch (LLM-required fixture checked only when an LLM is configured; otherwise it must be NEEDS_REVIEW).
- Tests for analytics correctness against hand-computed small datasets.

Checks: run `evaluate_samples.py` locally and show output.

---

# PHASE 6 — Simulation and benchmarks (real measurements only)

- `src/voxguard/simulation/`: seeded generators for synthetic and adversarial transcripts (paraphrased violations, long transcripts, PII-rich, injection attempts, duplicates). Record distribution parameters in outputs.
- `scripts/benchmark.py` and `scripts/simulate_adversarial.py` per `docs/BENCHMARK_REPORT.md` methodology: warm-up, repeated runs, open/closed-loop shapes, burst, duplicate-heavy mix; metrics: totals, throughput, avg/p50/p95/p99 (nearest-rank), error rate, peak RSS; record full environment; call `/system/invariants` at the end and fail the run if any count is non-zero.
- Run them yourself in M-LOCAL (deterministic-only) and M-MOCK modes; fill the **matching** tables in `docs/BENCHMARK_REPORT.md` with the real output and environment. Leave M-HOSTED-DB and M-LIVE-LLM as "NOT MEASURED" unless I run them and give you the output. Never extrapolate without labelling it PROJECTED.
- Report precision/recall per category on a generated labelled set (stating it is synthetic) with a seed different from any used in tests.

---

# PHASE 7 — Frontend

Implement `frontend/src` (React + TS + Vite + Tailwind + Recharts + Lucide) per `docs/ARCHITECTURE.md §8`: Overview, Call Monitoring, Call Details (evidence highlighting from offsets rendered as text nodes — never `dangerouslySetInnerHTML`; score breakdown; analysis history; audit trail; reprocess), Policies, Incidents, Analytics, System. Typed API client; sign-in screen taking the dashboard key (kept in memory/sessionStorage). Every page needs loading, error (with request id + retry) and empty states, and the filters listed in the doc. A banner appears when AI coverage is degraded. **No mock data path and no hardcoded metrics.** Add Vitest tests for states, filters, offset highlighting and a `<script>` transcript. Verify `npm run build` and that the built bundle contains no `GROQ`/`gsk_` strings.

---

# PHASE 8 — End-to-end, reproducibility, documentation, freeze

- Fix `Dockerfile`, `docker-compose.yml`, `Makefile` so `make run` works from a clean clone with only Docker installed: build, migrate, start, seed, ingest samples, print a summary, within 3 minutes — time it on a cold build and report the real duration.
- Verify a clean-container `pip install -r requirements.txt` and `npm ci` succeed.
- Run the full suite and the invariant suite; run `/system/invariants`.
- Reconcile every doc with the code (list each change). Update README status table to the truth.
- Draft the final `SUBMISSION.md` using only real results; keep ≤ 800 words (verify with `wc -w`); leave `[PLACEHOLDER]` for repo URL, commit SHA, and the AI-flaw incident unless a real one is documented in `docs/AI_ASSISTANCE_LOG.md` from this session — in that case cite the test that exposed it.
- Produce a final report: what works, what is partial, known limitations, and the exact commands I should run to demonstrate each invariant live.
