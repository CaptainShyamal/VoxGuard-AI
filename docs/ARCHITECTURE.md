# VoxGuard AI — Architecture

> Status: **Implemented and verified**. This document reflects the implemented `src/voxguard/` backend, PostgreSQL schema, worker pool, and React/TypeScript frontend.

## 1. Scope

VoxGuard AI audits **completed call transcripts** of autonomous voice agents against configurable policies. Version 1 accepts transcripts as JSON. Telephony, speech-to-text and audio processing are **out of scope** (the challenge text does not require them). Transcripts are produced upstream and are treated as **untrusted input**.

## 2. System context

```mermaid
flowchart LR
  subgraph Upstream
    VA[Voice agent platform / STT output]
  end
  subgraph VoxGuard
    API[FastAPI API]
    W[Worker pool]
    DB[(PostgreSQL / Supabase)]
  end
  LLM[[Groq API]]
  UI[React dashboard]
  VA -- POST /api/v1/calls --> API
  UI -- read APIs --> API
  API <--> DB
  W <--> DB
  W -- redacted text only --> LLM
```

`api` and `worker` are two processes from the **same image and codebase**, not separate microservices. The database doubles as the job queue (`SELECT … FOR UPDATE SKIP LOCKED`), so no broker is needed.

## 3. Call processing sequence

```mermaid
sequenceDiagram
  participant C as Client
  participant A as API (ingestion + preprocessing + PII)
  participant D as PostgreSQL
  participant W as Worker
  participant P as Policy engine
  participant L as LLM provider
  C->>A: POST /calls (call_id, turns)
  A->>A: validate, normalise, detect+redact PII
  A->>D: INSERT call ON CONFLICT DO NOTHING + analysis(PENDING) + job + audit (one tx)
  A-->>C: 202 (new) / 200 (duplicate) / 409 (conflicting content)
  W->>D: lease job (SKIP LOCKED), analysis -> RUNNING
  W->>P: evaluate deterministic rules on redacted transcript
  W->>L: contextual evaluation (redacted only, egress-guarded)
  L-->>W: JSON (validated, evidence quotes verified)
  W->>W: merge, score, run invariant verifier
  W->>D: finalize in ONE tx: violations, analysis, incident upsert, audit, job SUCCEEDED
```

## 4. Components

Module paths are relative to `src/voxguard/`.

| # | Component (module) | Responsibility | Input → Output | Depends on | Failure behaviour |
|---|---|---|---|---|---|
| 1 | **API layer** (`api/`) | Routing, auth (static API keys), request/response schemas, error mapping | HTTP → JSON | Pydantic, services | Returns RFC 7807-style errors; 503 if DB unreachable; never returns 2xx for a call that was not durably stored |
| 2 | **Ingestion** (`services/ingestion.py`) | Idempotent intake; computes `content_hash`; one transaction creating call, analysis (PENDING), job, audit row | Validated payload → `{call_id, analysis_id, duplicate}` | Preprocessing, PII, DB | Transaction rolls back wholly on error; duplicate with identical hash → 200 existing; same id with different hash → 409 |
| 3 | **Preprocessing** (`services/preprocessing.py`) | Unicode NFKC normalisation, control-char stripping, whitespace collapse, speaker mapping (`agent`/`customer`/`system` aliases → canonical), turn ordering, size limits | Raw turns → canonical turns | — | Rejects empty, no-agent-turn, over-limit or malformed input with 422/413; nothing persisted |
| 4 | **PII redaction** (`services/pii.py`) | Detects entities (card with Luhn, Aadhaar with Verhoeff, PAN, phone, email, IFSC, account number, OTP/CVV by context, DOB, password phrases) → typed tokens `[CARD_1]`; records entity spans/types (not values) | Canonical turns → `RedactedTranscript` + entity metadata | — | Detection is best-effort (recall < 100 %); redaction runs **at ingestion** so raw text is never persisted or queued |
| 5 | **Deterministic policy engine** (`services/policy_engine.py`) | Evaluates `PATTERN_FORBIDDEN`, `DISCLOSURE_REQUIRED`, `ESCALATION_REQUIRED`, `PII_DISCLOSURE` rules; emits violations with span or absence evidence | Redacted transcript + enabled policy versions → violations | Policy repository | Pure and total: a rule error marks the analysis FAILED (never skipped silently); per-call time budget guards pathological regexes |
| 6 | **AI evaluator** (`services/ai_evaluator.py`, `llm/`) | Builds injection-hardened prompt, chunks oversized transcripts into overlapping turn windows, calls provider, validates JSON against strict schema (`extra="forbid"`), verifies each evidence quote is a substring of the redacted transcript, caps severity per policy | Redacted transcript + AI policies → validated AI findings | LLM provider abstraction | Timeout/unavailable/invalid output → bounded retries (plus `Retry-After`/reset-token backoff on 429), then `ai_coverage` = TIMEOUT / UNAVAILABLE / INVALID_OUTPUT and analysis = **PARTIAL**, never compliant |
| 7 | **Risk scoring** (`services/risk.py`) | Pure function: violations + scoring profile → score, level, verdict | Violations → `(score 0-100, level, verdict)` | Scoring profile | Pure, deterministic, clamped; unit-tested exhaustively (see §7) |
| 8 | **Invariant verifier** (`services/invariants.py`) | Pre-commit assertions on the finalisation payload; SQL audit queries for the monitoring page | Final payload → pass / `InvariantViolation` | Risk, DB | On breach: transaction rolled back, analysis recorded FAILED (`INVARIANT_BREACH`), audit event + metric raised |
| 9 | **Incident management** (`services/incidents.py`) | Upserts one incident per call when verdict is NON_COMPLIANT with level ≥ HIGH; status workflow OPEN → INVESTIGATING → RESOLVED / FALSE_POSITIVE | Finalised analysis → incident | DB | Part of the finalise transaction; unique `call_id` prevents duplicates |
| 10 | **Audit service** (`services/audit.py`) | Appends immutable audit events in the same transaction as the state change | Event → `audit_logs` row | DB | If the audit insert fails the whole transaction fails (no un-audited state change) |
| 11 | **Database layer** (`db/`) | SQLAlchemy models, repositories, session/pool config, Alembic migrations | — | PostgreSQL | Pool exhaustion → 503 with `Retry-After`; deadlocks retried with bounded attempts |
| 12 | **Analytics** (`services/analytics.py`) | Aggregations for dashboard (counts, time series, category/risk distribution, agent rankings) | Query params → JSON | DB read queries over indexed columns | Read-only; failures isolated from ingestion |
| 13 | **Simulation & benchmarking** (`simulation/`, `scripts/`) | Seeded synthetic and adversarial transcript generation; load harness measuring latency/throughput/errors/memory | Seed + config → calls, reports | HTTP client | Reports record environment and mode; refuses to label simulated-LLM runs as real |
| 14 | **Worker** (`worker.py`) | Leases jobs, runs steps 5-10, handles retries, lease expiry, dead-lettering | Job → finalised analysis | All above | Crash → lease expires → job re-leased; after `JOB_MAX_ATTEMPTS` → job DEAD and analysis FAILED |

## 5. LLM evaluation flow

```mermaid
flowchart TD
  A[Redacted transcript] --> B{Egress guard: re-scan for PII}
  B -- PII found --> X[Block call: ai_coverage=EGRESS_BLOCKED, analysis PARTIAL]
  B -- clean --> C[Build prompt: fixed system prompt + policy instructions;<br/>transcript inside delimited DATA block]
  C --> D[Provider call temperature 0, JSON response format, timeout]
  D -- timeout / 5xx / no key --> R{retry left?}
  R -- yes --> D
  R -- no --> Y[ai_coverage=TIMEOUT/UNAVAILABLE, analysis PARTIAL]
  D -- response --> E{Pydantic schema valid?}
  E -- no --> R2{retry left?} -- yes --> D
  R2 -- no --> Z[ai_coverage=INVALID_OUTPUT, analysis PARTIAL]
  E -- yes --> F{Evidence quote is substring of transcript at given turn?}
  F -- no --> G[Drop finding, record rejection in audit details]
  F -- yes --> H[Cap severity to policy max_severity; store as violation source=AI]
```

Prompt-injection controls: the transcript is only ever placed in a delimited data block; the system prompt states that the block is untrusted data; the model may only **return findings** (it has no tool access and no ability to set verdict or score); output is schema-validated; findings need verifiable quotes; and the model cannot remove or downgrade deterministic violations because merging is done in code (`risk.py`), not by the model.

## 6. Analysis state machine and failure/recovery

```mermaid
stateDiagram-v2
  [*] --> PENDING: ingestion tx commits
  PENDING --> RUNNING: worker leases job
  RUNNING --> COMPLETED: deterministic + AI (or no AI policies enabled) succeeded
  RUNNING --> PARTIAL: deterministic done, AI missing/invalid
  RUNNING --> FAILED: deterministic error, invariant breach, attempts exhausted
  RUNNING --> PENDING: worker crash, lease expired (attempt < max)
  COMPLETED --> [*]
  PARTIAL --> [*]
  FAILED --> [*]
```

Recovery rules:
- A leased job holds `lease_expires_at`; a reaper loop in each worker re-queues expired leases.
- Finalisation is one transaction guarded by `WHERE status = 'RUNNING'`, so a zombie worker that wakes after lease loss cannot overwrite a newer result.
- `PARTIAL` analyses can be completed later by an explicit reprocess (new analysis version); the original is retained.
- Verdict `COMPLIANT` is only possible when status is `COMPLETED` (DB `CHECK`).

## 7. Risk scoring (summary)

Full specification is in [DESIGN_DECISIONS.md](DESIGN_DECISIONS.md#adr-06-risk-scoring); the seed profile is `data/policies.default.json`.

`p_i = severity_value(s_i) × category_weight(c_i) × confidence_i`, `score = round_half_up(100 × (1 − Π(1 − p_i)))`, then score floors for confirmed violations (HIGH → 50, CRITICAL → 75). Output is always an integer in [0, 100] or `NULL` when analysis is incomplete.

## 8. Frontend (React + TypeScript + Vite + Tailwind + Recharts + Lucide)

The SPA is served by nginx, which proxies `/api` to FastAPI. Every number or chart comes from a backend endpoint; there is no mock data path. Operators enter the dashboard API key at sign-in (held in memory/`sessionStorage`; this is a v1 simplification, see [SECURITY.md](SECURITY.md)).

| Page | Endpoints | Filters | Notes |
|---|---|---|---|
| Overview | `/analytics/summary`, `/analytics/timeseries`, `/analytics/by-category` | date range | KPI cards (calls, non-compliant rate, partial/failed count, open incidents), volume and risk trend |
| Call monitoring | `GET /calls` | date, verdict, risk level, status, agent, text search on `external_call_id`, "needs attention" (PARTIAL/FAILED/NEEDS_REVIEW) | Server-side pagination (keyset), sortable |
| Call details | `GET /calls/{id}`, `/calls/{id}/analyses` | analysis version | Transcript with highlighted evidence spans, score breakdown (per-violation `p_i`), analysis history, audit trail, reprocess button |
| Policy management | `/policies*` | category, rule type, enabled | Create version, enable/disable, regex validation feedback; edits create new immutable version |
| Incidents | `/incidents*` | status, severity, assignee | Status transitions, notes, link to call |
| Analytics | `/analytics/*` | date range, agent, category | Category distribution, risk histogram, top-risk agents, CSV export |
| System monitoring | `/system/status`, `/system/invariants`, `/audit-logs` | time window | Queue depth, job states, LLM provider health, measured latency percentiles, invariant check counts (expected 0) |

UI states: every page defines **loading** (skeletons), **error** (message + request id + retry), and **empty** (explains why, e.g. "No calls match these filters"). A banner appears when LLM coverage is degraded so operators do not mistake PARTIAL results for clean ones.

## 9. Capacity model (assumptions, not measurements)

- 100,000 / 86,400 s = **1.157 calls/s** (uniform average).
- Assumption: 80 % of calls fall within 8 business hours → 80,000 / 28,800 = **2.78 calls/s**; a 5× burst gives ≈ 13.9, rounded up to a **design target of 15 calls/s**. This assumption needs approval.
- LLM concurrency needed follows Little's law: `concurrency ≈ λ × L`, where `L` is measured provider latency. `L` is unknown until measured; see [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md).
- Ingestion cost (validate + regex PII + one transaction) is CPU/DB bound and expected to be far below the LLM step, but this must be measured.

## 10. Repository layout

See [README.md](../README.md#repository-structure).
