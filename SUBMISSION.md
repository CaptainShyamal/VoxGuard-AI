# VoxGuard AI
**Problem 4 — AI Voice Agent Safety & Invariant Verification**

- **Candidate:** Shyamal Jana · **Institution:** VIT-AP University · **Roll Number:** 23BCE7177
- **Repository:** [CaptainShyamal/VoxGuard-AI](https://github.com/CaptainShyamal/VoxGuard-AI)
- **Target Commit SHA:** Final frozen SHA submitted separately.

## 1. Problem Definition
Voice agents handling up to 100,000 calls daily challenge policy-violation detection, sensitive-data protection, and audit reliability.

VoxGuard AI audits JSON call transcripts across eight compliance categories, including sensitive-data disclosure, misleading claims, unauthorized commitments, missing disclosures, missed escalations, and contextual violations.

**Design target:** 100,000 calls/day (`1.16/s` avg, `2.78/s` 8-hour window, `15/s` burst). Scope: transcripts only, no audio/telephony.

## 2. Solution Approach with Use Case
**Use case:** A compliance analyst investigates flagged calls and reviews policy violations.

- Upstream systems submit JSON transcripts via authenticated ingestion APIs.
- Unicode normalization, speaker canonicalization, and synchronous PII redaction run before database persistence.
- One PostgreSQL transaction inserts the call, `PENDING` analysis, processing job, and audit row.
- Workers run deterministic policies followed by contextual Groq evaluation over redacted transcripts.
- Risk scoring, invariant verification, and atomic finalization produce traceable violations and incidents.
- Duplicate submissions deduplicate via `(source_system, external_call_id)` and HMAC-SHA256 `content_hash`.

## 3. User Interface Design
React 18, TypeScript, Tailwind CSS, and Recharts dashboard served by unprivileged Nginx (`DASHBOARD_API_KEY` sign-in), backed exclusively by live backend APIs without mock data. Seven operational views provide:
- Overview and compliance metrics (`Not scored` when `COMPLETED == 0`)
- Call monitoring and transcript evidence
- Detailed analysis and risk breakdown
- Policy management and dry-run validation
- Incident investigation and event history
- Analytics and CSV export
- System health, latency, and invariant monitoring

## 4. System Architecture & Technical Approach
**Backend:** FastAPI, `asyncio` worker pool, SQLAlchemy 2, psycopg 3, and Alembic sharing one Docker image, backed by PostgreSQL 16.6 (Supabase PostgreSQL 17.12 compatibility with deny-all RLS).  
**Pipeline:** Ingestion → PII Redaction → ACID Persistence → Job Leasing → Policy Evaluation → Risk Scoring → Invariant Verification → Atomic Finalization.

Deterministic rules run before contextual AI policies. Groq (`openai/gpt-oss-120b`) receives only redacted transcripts after an egress PII scan; responses undergo strict Pydantic (`extra="forbid"`) and substring-evidence checks.

Bounded noisy-OR risk scoring runs in code:

$$p_i = s_i \times w_i \times c_i, \qquad R = \mathrm{round\_half\_up}\!\left(100\left[1 - \prod_i (1 - p_i)\right]\right)$$

Confirmed severity floors are `HIGH >= 50` and `CRITICAL >= 75`; `FAILED` or violation-free `PARTIAL` runs score `NULL`. The LLM returns findings only and cannot set verdicts or override critical deterministic rules.

## 5. Invariants, Concurrency & Edge Conditions
Ten invariants (`I1–I10`) pair application verification with PostgreSQL constraints and triggers:
- Idempotent ingestion and duplicate-content conflicts (`202`/`200`/`409`).
- Critical violations cannot originate from `AI_CONTEXTUAL` rules.
- Every violation stores non-empty span offsets or absence explanations.
- `COMPLIANT` requires `COMPLETED`; failed or incomplete AI evaluations never silently pass.
- `call_analyses` are append-only; terminal runs enforce `audit_logs` via deferred trigger.
- Lease expiry, retry limits, and `WHERE status = 'RUNNING'` finalization prevent zombie-worker overwrites.

Tests covered 50 parallel duplicates, 500 distinct requests, four-worker processing, killed workers, concurrent reprocessing, and SQL invariant-breach attempts.

## 6. Empirical Benchmarks & Performance Metrics
Measured with `scripts/benchmark.py` on a 12-vCPU WSL2 Docker host; zero invariant violations across all classes:

| Benchmark | Measured Result |
|---|---|
| `M-LOCAL` (1,000 deterministic calls) | `42.54/s` E2E; `69.95/s` ingest; API p95 `325.3 ms`; peak RSS `207.1 MB` |
| `M-LOCAL` burst (`15/s`, 30% dup) | `0%` errors; drained `0.16 s` after final POST |
| `M-MOCK` (200 calls, 250 ms mock) | `14.71/s` E2E; E2E p95 `317.2 ms` |
| `M-HOSTED-DB` (100 Supabase calls) | `0.22/s` E2E; API p95 `3.27 s` |
| `M-LIVE-LLM` (50 Groq calls) | `34 COMPLETED`; `16 PARTIAL` (HTTP 429); `0%` invalid JSON |

**Capacity projection:** ~1.84M deterministic calls/day (50% utilization); sustained `15/s` live-LLM bursts require ~17–24 concurrent slots under stated assumptions (projections, not measurements).

## 7. Trade-Off Analysis & Scalability Limits
- PostgreSQL `SKIP LOCKED` simplifies transactional job creation compared with Kafka/Celery but increases polling and queue contention at scale.
- Pattern-based PII redaction favors explainability over recall and adds ingestion CPU cost.
- At 10× scale (`150 calls/s`, ~1M/day), main constraints are LLM quotas, PostgreSQL write/queue contention, and analytics queries—addressed via broker queueing, partitioning/archival, read replicas, deterministic-first triage, RE2, and DB/worker regional co-location.

## 8. AI Assistance Audit Log
- **Tools used:** Claude (design/docs), Coding Agent (implementation/tests), Groq `openai/gpt-oss-120b` (runtime inference).
- **Defects caught and fixed:** (1) ReDoS screening skipped `]` without checking outer quantifiers (`([a-zA-Z]+)*`), caught by adversarial regex testing; (2) `create_app` settings override missed FastAPI `Depends(get_settings)`, caught via 401 auth test; (3) Compose parsed inline `.env.example` comments literally, fixed in config/examples. See `docs/AI_ASSISTANCE_LOG.md`.
