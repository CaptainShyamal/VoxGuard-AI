# VoxGuard AI
### Problem 4 — AI Voice Agent Safety & Invariant Verification

**Candidate:** Shyamal Jana | **Institution:** VIT-AP University | **Roll Number:** 23BCE7177  
**Repository:** https://github.com/CaptainShyamal/VoxGuard-AI  
**Target Commit SHA:** Final frozen SHA on `main` (submitted separately)

## 1. Problem Definition
Voice agents at 100,000 calls/day (`1.157/s` avg, `2.78/s` 8h window, `15/s` 5× burst assumption) require auditing across eight categories: unauthorized guarantees, misleading claims, missing disclosures, sensitive-data disclosure, abuse, missed escalation, unauthorized commitments, and context-dependent breaches. VoxGuard fails safe—preventing duplicate records, protecting PII externally, and never marking incomplete analyses compliant. Scope: JSON transcripts only, no audio/telephony.

## 2. Solution Approach with Use Case
**Use case:** A compliance analyst reviews flagged calls and updates a policy.
1. Submit transcripts via `POST /api/v1/calls` or `/calls/batch`.
2. Normalize Unicode, canonicalize speakers, and redact PII before persistence.
3. One PostgreSQL transaction inserts call, `PENDING` analysis, job, and audit record.
4. Workers lease jobs, execute versioned deterministic rules, and run Groq evaluation on redacted text.
5. Score risk, check invariants, and atomically finalize violations, incidents, and audit rows.
6. Analysts inspect evidence, resolve incidents, update policies, and reprocess calls.

Deduplicates via `(source_system, external_call_id)` and HMAC-SHA256 content hash.

## 3. User Interface Design
React 18, TypeScript, Tailwind CSS, and Recharts dashboard (unprivileged Nginx) provides seven live-API views with zero mock data:
- Overview metrics and Calls monitoring
- Call Details (redaction chips, inline evidence, score breakdown)
- Policy validation/versioning and Incident investigation/event timeline
- Analytics (CSV export) and System health, latency, and invariant monitoring

## 4. System Architecture & Technical Approach
**Backend & DB:** Shared Docker image running FastAPI API and `asyncio` workers (SQLAlchemy 2, psycopg 3, Alembic) on PostgreSQL 16.6 (Supabase PostgreSQL 17.12 compatibility, deny-all RLS).  
**Pipeline:** Ingestion → PII Redaction → ACID Persistence → Job Leasing → Policy Evaluation → Risk Scoring → Invariant Verification → Atomic Finalization.

Deterministic rules precede contextual AI. Groq (`openai/gpt-oss-120b`) receives redacted transcripts post-egress PII scan via overlapping chunks, untrusted-data delimiters, Pydantic `extra="forbid"`, and evidence-substring checks.

**Risk scoring (`services/risk.py`):** Per violation `pᵢ = severity × weight × confidence`; `score = round_half_up(100 × (1 − Π(1 − pᵢ)))`, bounded 0–100 with confirmed floors (`HIGH >= 50`, `CRITICAL >= 75`). Failed or violation-free partial runs score `NULL`. LLM returns findings only—never verdicts or critical-rule overrides.

## 5. Invariants, Concurrency & Edge Conditions
Ten invariants (`I1–I10`, `docs/INVARIANTS.md`) span code checks and PostgreSQL constraints/triggers:
- **Idempotency & critical rules:** Unique `(source_system, external_call_id)`, `ON CONFLICT DO NOTHING`, HMAC hash; critical violations never `AI_CONTEXTUAL`.
- **Evidence, bounds & AI safety:** Valid evidence required; 0–100 bounds; malformed/incomplete AI never `COMPLIANT`; `RedactedTranscript` + egress PII scan.
- **Consistency & recovery:** `COMPLIANT => COMPLETED`; append-only analyses + audit trigger; expired leases reclaimed, `JOB_MAX_ATTEMPTS -> DEAD`, `status = 'RUNNING'` finalization guard.

**Tested edges:** Empty/large calls, injection, malformed JSON, timeouts/HTTP 429, 50 parallel identical POSTs, 500 distinct POSTs, 4-worker drain, killed workers, concurrent reprocess, SQL breaches.

## 6. Empirical Benchmarks & Performance Metrics
**Environment:** 12-vCPU WSL2 Docker host, `scripts/benchmark.py`, seeded synthetic calls; 0 invariant violations across all four classes.

| Benchmark | Measured result |
|---|---|
| `M-LOCAL` (1,000 deterministic) | 42.54/s E2E; 69.95/s ingest; API p95 325.3 ms; RSS 207.1 MB |
| `M-LOCAL` burst (15/s, 30% dup) | 0.0% errors; drained 0.16 s post-burst |
| `M-MOCK` (200 calls, 250 ms, c=8) | 14.71/s E2E; p95 317.2 ms; 0.32 s drain |
| `M-HOSTED-DB` (100 Supabase WAN) | 2.76/s ingest; 0.22/s E2E; API p95 3.27 s |
| `M-LIVE-LLM` (50 Groq, 0.30/s) | 34 COMPLETED; 16 PARTIAL (429); 0% invalid JSON |

**Projected, not measured:** ~1.84M deterministic calls/day (50% utilization); Little's Law estimates ~17–24 concurrent LLM slots for 15/s live bursts.

## 7. Trade-Off Analysis & Scalability Limits
`SKIP LOCKED` simplifies transactional enqueue vs Kafka/Celery but adds polling/queue contention. Regex PII favors auditability over recall plus ingestion CPU; static keys lack user RBAC. At 10× (~1M/day, 150/s burst), LLM quotas, Postgres contention, and analytics scans constrain throughput.

**Scaling path:** Broker queue, partitioning/archival, read replicas, deterministic-first triage, RE2, regional DB/worker co-location.

## 8. AI Assistance Audit Log
**Tools:** Claude (blueprint/docs), Coding agent (implementation/tests), Groq `openai/gpt-oss-120b` (runtime inference only).

**Fixed AI defects:**
1. `_has_nested_unbounded_quantifier` skipped `]` ignoring trailing quantifiers, passing `([a-zA-Z]+)*` until caught by `test_t5_redos_static_screen_rejects_pathological_regexes`.
2. `create_app(settings_override)` skipped overriding `get_settings`, returning 401 in `test_a02_ingest_codes_and_batch_and_a03_keyset_pagination`.
3. Compose treated `.env.example` inline comments as literal `GROQ_API_KEY` values (`auth_error` vs `unconfigured`), fixed in `.env.example`/`config.py`. Details: `docs/AI_ASSISTANCE_LOG.md`.
