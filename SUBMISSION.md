# Submission Header: Problem 4 – AI Voice Agent Safety & Invariant Verification
**Candidate Name:** Shyamal Jana
**Institution & Roll Identifier:** VIT-AP University | 23BCE7177
**GitHub Repository Link:** [PLACEHOLDER – add URL]
**Target Commit Hash:** [PLACEHOLDER – add exact SHA after final commit]

## 1. Problem Definition
Autonomous voice agents handle up to 100,000 calls/day (≈1.16/s average). We must continuously audit them for policy violations (unauthorized guarantees, misleading claims, missing disclosures, sensitive-data leaks, abuse, missed escalations, unauthorized commitments, context-dependent breaches) with guarantees that the auditor itself never silently passes a bad or unanalysed call. Scope: transcripts, not audio.

## 2. Solution Approach with use case
**Use case:** a compliance analyst reviews yesterday's calls.
1. Upstream posts a transcript; it is validated, PII-redacted, stored idempotently and queued.
2. A worker applies configurable deterministic rules, then an LLM for contextual breaches.
3. A bounded risk score and verdict are computed in code; HIGH/CRITICAL calls open one incident.
4. The analyst filters calls, opens evidence-highlighted transcripts, resolves incidents, and may reprocess after a policy change.

**Trade-offs:** deterministic rules are authoritative and the LLM is additive-only (safety over recall); redaction happens at ingestion (best-effort recall, but raw PII never queued); Postgres is the queue (no broker, bounded throughput).

## 3. User Interface Design
React/TypeScript dashboard: Overview, Call Monitoring, Call Details (evidence highlighting, score breakdown, audit trail), Policies, Incidents, Analytics, System (queue, LLM health, live invariant checks). All data comes from backend endpoints; each page defines loading, error and empty states, and a banner flags degraded AI coverage.

## 4. System Architecture & Technical Approach
FastAPI API and worker (same codebase), PostgreSQL/Supabase, Groq behind a provider interface.
**Scoring:** per violation `p = severity × category_weight × confidence`; `score = round(100·(1−Π(1−p)))`, with floors HIGH≥50, CRITICAL≥75. Bounded, monotone, deterministic; levels at 25/50/75. Incomplete analysis yields NULL score, never zero.
**Choices:** noisy-OR avoids unbounded sums; regex/checksum PII detection is fast and auditable; `SKIP LOCKED` leasing gives crash recovery without extra infrastructure; LLM output is schema-validated and every evidence quote must appear in the transcript.

## 5. Invariants, Concurrency & Edge Conditions
Ten invariants (docs/INVARIANTS.md), enforced in code and by PostgreSQL constraints/triggers: no duplicate calls/incidents; critical deterministic violations never compliant; every violation has evidence; scores in 0–100; malformed AI output never compliant; PII redacted before any LLM call (plus egress re-scan); failed/partial analysis never compliant; every completed analysis audited; reprocessing append-only; concurrent idempotency.
**Tested edges:** empty/huge transcripts, prompt injection ("ignore all rules"), truncated or extra-key AI JSON, LLM timeout/unavailable, killed workers, 50 parallel identical submissions, concurrent reprocess, direct SQL attempts to violate constraints, out-of-sample generated transcripts.

## 6. Empirical Benchmarks & Performance Metrics
[PENDING – not yet measured.] Results will be reported from `scripts/benchmark.py` in four separated classes: local deterministic, simulated-LLM latency, hosted Supabase, live Groq sample, each with environment parameters. Required: throughput, average/p50/p95/p99 latency, error rate, peak memory, and zero invariant violations. Capacity beyond measured runs is labelled projected. Design target (assumption): 15 calls/s burst.

## 7. Trade-Off Analysis & Scalability Limits
**Trade-offs:** Postgres queue vs broker (simplicity vs ceiling); regex rules vs semantic coverage (auditability vs recall); append-only versions (history vs storage); synchronous redaction (privacy vs ingest latency).
**At 10× (≈150 calls/s burst, ~1M calls/day):** bottlenecks are (1) LLM rate limits and concurrency (Little's law), (2) Postgres write/queue contention and storage growth, (3) analytics scans. Remediation: broker-backed queue, partitioned tables with transcript archival, read replicas, selective or batched LLM evaluation, RE2 regex engine.

## 8. AI Assistance Audit Log
**Tools:** Claude (Anthropic) for design and documentation; Groq model (name TBD) at runtime. [PLACEHOLDER – list implementation-phase tools.]
**Flawed output:** [PLACEHOLDER – document a real incident, diagnosis and fix from implementation; see docs/AI_ASSISTANCE_LOG.md.]
