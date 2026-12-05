# VoxGuard AI — Design Decisions

Each decision lists context, choice, and trade-off so it can be defended or changed in review.

## ADR-01: Transcript-only input
- **Choice:** v1 ingests JSON transcripts. No telephony, STT or audio.
- **Why:** The challenge asks for a validation framework over agent behaviour; transcripts are the minimal sufficient input. Adding audio multiplies scope without improving policy verification.
- **Trade-off:** Cannot detect audio-only signals (tone, interruptions). An STT adapter can feed the same endpoint later.

## ADR-02: Deterministic engine is authoritative; LLM is additive-only
- **Choice:** Verdict and score are computed in code (`risk.py`). The LLM returns *findings*; it cannot remove, downgrade, or override deterministic violations, and cannot set verdict or score. Policies with `is_critical` cannot be `AI_CONTEXTUAL` (DB `CHECK`).
- **Why:** Satisfies "LLM must not override a deterministic critical violation" structurally rather than by prompt wording.
- **Trade-off:** The LLM cannot clear deterministic false positives; operators resolve those via incident `FALSE_POSITIVE`.

## ADR-03: Redact at ingestion; raw text never persisted or queued
- **Choice:** PII is detected and replaced by typed tokens inside the ingestion request, before the DB write. Only `RedactedTranscript` objects can be passed to the LLM provider interface, and an egress guard re-scans the outbound text.
- **Why:** Invariant 6 holds for the worker, the DB, logs and the LLM by construction; a crash cannot leave raw PII in a queue.
- **Trade-off:** Detection is best-effort (regex + checksum + context), so recall below 100 % is a residual risk (see SECURITY.md). Rules needing exact values (e.g. "agent spoke a card number") rely on detected entity *types*, not values. Costs a few ms of CPU per request.

## ADR-04: Postgres as job queue (`SKIP LOCKED`)
- **Choice:** `processing_jobs` table + leases; no Redis/Celery/Kafka.
- **Why:** The challenge warns against unnecessary technology. Enqueue is in the same transaction as the call insert, giving exactly-once *enqueue* for free; this removes a dual-write failure class.
- **Trade-off:** Queue throughput is bounded by Postgres; at ≈ 15 jobs/s this is expected to be comfortable but must be measured. At ≥ 10× scale we migrate to a broker (see §7 of SUBMISSION).

## ADR-05: Idempotency via natural key + HMAC content hash
- **Choice:** `UNIQUE(source_system, external_call_id)`, atomic `ON CONFLICT DO NOTHING`. Same key + same hash → 200 with the existing ids; same key + different hash → 409.
- **Why:** Database-enforced, so correct under concurrency without app-level locks. The hash is HMAC-SHA256 over the *redacted* canonical payload so a stored hash cannot be brute-forced back to low-entropy PII.
- **Trade-off:** Two payloads differing only in PII values hash identically and are treated as duplicates.

## ADR-06: Risk scoring
**Inputs per violation *i*:** severity `s_i` ∈ {LOW 0.10, MEDIUM 0.30, HIGH 0.60, CRITICAL 0.90}; category weight `w_i` ∈ (0,1] (SENSITIVE_INFO 1.0, FINANCIAL_GUARANTEE 1.0, MISLEADING_CLAIM 0.9, FAILURE_TO_ESCALATE 0.9, COMMITMENT 0.8, CONTEXT_DEPENDENT 0.8, MISSING_DISCLOSURE 0.7, ABUSIVE 0.7); confidence `c_i` ∈ [0,1] (deterministic = 1; AI = model-reported, clamped).

**Formula (noisy-OR):** `p_i = s_i · w_i · c_i`; `raw = 1 − Π(1 − p_i)`; `score = round_half_up(100 · raw)`.
- Bounded: each `p_i ∈ [0,1)` so `raw ∈ [0,1)`; clamp to 0-100 defensively.
- Monotone: adding a violation never lowers the score. Diminishing: many small violations cannot exceed what one near-certain critical does.
- **Floors** for *confirmed* violations (deterministic, or AI with `c ≥ 0.70`): HIGH → score ≥ 50, CRITICAL → score ≥ 75.
- **Levels:** LOW 0-24, MEDIUM 25-49, HIGH 50-74, CRITICAL 75-100.

**Verdict rules (in order):**
1. status FAILED → `INCOMPLETE`, score NULL.
2. any confirmed violation → `NON_COMPLIANT`.
3. violations exist but all AI with `c < 0.70` → `NEEDS_REVIEW` (score computed, not floored).
4. status PARTIAL and no violations → `NEEDS_REVIEW`, score NULL (unknown, not zero).
5. status COMPLETED and no violations → `COMPLIANT`, score 0, level LOW.
PARTIAL with deterministic violations → `NON_COMPLIANT`, `score_is_lower_bound = true`.

**Worked examples (seed profile):**

| Case | Violations (s, w, c) | `p_i` | Raw → score | Result |
|---|---|---|---|---|
| A | Recording disclosure missing MEDIUM (0.30, 0.7, 1) + abusive HIGH (0.60, 0.7, 1) | 0.21, 0.42 | 1 − 0.79·0.58 = 0.5418 → **54** | HIGH |
| B | Guarantee CRITICAL (0.90, 1.0, 1) | 0.90 | 0.90 → **90** | CRITICAL |
| C | AI-only HIGH, c = 0.85 (0.60, 0.8, 0.85) | 0.408 | 0.408 → 41, floor HIGH → **50** | HIGH |
| D | AI-only HIGH, c = 0.55 (0.60, 0.8, 0.55) | 0.264 | **26**, no floor | MEDIUM, verdict NEEDS_REVIEW |
| E | CRITICAL (1.0 w) + HIGH (0.9 w) + MEDIUM (0.7 w) | 0.90, 0.54, 0.21 | 1 − 0.10·0.46·0.79 = 0.96366 → **96** | CRITICAL |
| F | No violations, COMPLETED | — | 0 | LOW, COMPLIANT |
| G | AI timeout, no deterministic violations | — | NULL | NEEDS_REVIEW (never COMPLIANT) |

These values are not tuned on data; they are an explicit, auditable starting profile. Calibration against labelled calls is future work and must not be claimed until done. The profile is versioned (`scoring_profiles`) and each analysis stores the profile id.

## ADR-07: Append-only analyses; reprocessing creates a new version
- **Choice:** Each (re)run inserts a new `call_analyses` row (`analysis_version + 1`). `calls.current_analysis_id` moves only when the new analysis reaches COMPLETED or PARTIAL; a FAILED reprocess leaves the previous result as current. Terminal analyses and violations are immutable (triggers).
- **Why:** Invariant 9; full history for audits.
- **Trade-off:** More rows (storage), but cheap relative to transcripts.

## ADR-08: Incompleteness is explicit
Failed or partial analysis yields `INCOMPLETE`/`NEEDS_REVIEW` with NULL score, enforced by DB `CHECK`s. The dashboard shows a "needs attention" queue rather than counting these as compliant.

## ADR-09: LLM output is verified, not trusted
Schema validation (Pydantic), mandatory evidence quote that must be a substring of the redacted turn text, severity capped by policy, temperature 0, single retry. The provider is behind an interface (`llm/base.py`) with `GroqProvider` and `DisabledProvider`; the model name is configuration. Groq JSON mode guarantees valid JSON syntax, not schema conformance, so our own validation remains necessary. Model availability and rate limits must be verified on the account before benchmarks.

## ADR-10: Regex rule engine with safeguards
Policies are data (`definition` JSON) so they are configurable without redeploy. Regexes are length-limited, compiled at write time, statically screened for nested unbounded quantifiers, and executed with a per-call time budget. Python's `re` has no timeout, so the guard is heuristic plus input-size bounds; a linear-time engine (RE2) is the documented upgrade if policies come from less trusted authors.

## ADR-11: Local Postgres by default, Supabase by configuration
The mandated one-command run must work on an evaluator machine with no credentials, so Compose ships a local PostgreSQL. Supabase is supported by changing `DATABASE_URL` / `MIGRATION_DATABASE_URL`. Benchmarks must say which was used. **Needs approval** (see README "Assumptions").

## ADR-12: Static API keys for v1
Two keys (`INGEST_API_KEY`, `DASHBOARD_API_KEY`) compared in constant time. Simple and sufficient for evaluation; no per-user identity, so `actor` in audit logs is a role or a client-supplied operator label. Production needs OIDC/SSO and RBAC.

## ADR-13: Audit without hash chain
Append-only triggers + revoked privileges give tamper *resistance* against application bugs, not against a DB superuser. Hash chaining was rejected for v1 because a global chain serialises writers (hurts the concurrency invariant).
