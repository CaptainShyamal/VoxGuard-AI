# VoxGuard AI — Invariants

Tests are marked `@pytest.mark.invariant` and run with `make test-invariants`. "Enforced" lists layers from outermost to innermost; the last layer (database) is the backstop that holds even if application code is buggy.

## I1 — Duplicate submissions create no duplicate calls or incidents
- **Rule:** One `(source_system, external_call_id)` → exactly one `calls` row, one first analysis, one job, at most one incident.
- **Why:** Upstream retries and at-least-once delivery are normal; duplicates would inflate violation counts and spawn repeat incidents.
- **Enforced:** `UNIQUE(source_system, external_call_id)`; `INSERT … ON CONFLICT DO NOTHING`; `UNIQUE(incidents.call_id)`; `UNIQUE(processing_jobs.analysis_id)`.
- **Tested:** submit the same payload 10× sequentially → counts all 1, responses 202 then 200; same id with different content → 409 and original untouched.
- **On failure:** DB rejects the insert; API returns 200/409 with the existing ids; `DUPLICATE_SUBMISSION` audit row.

## I2 — A critical deterministic violation never silently becomes compliant
- **Rule:** If any enabled `is_critical` deterministic rule fires, verdict is `NON_COMPLIANT`, level `CRITICAL`, score ≥ 75, regardless of AI output.
- **Why:** The deterministic engine is the authority for configured critical rules.
- **Enforced:** `risk.py` applies floors in code; LLM output cannot remove violations; invariant verifier asserts before commit; DB `CHECK is_critical ⇒ rule_type <> 'AI_CONTEXTUAL'`.
- **Tested:** transcripts with injection text, AI returning "compliant", AI timeout, AI malformed output — all still `NON_COMPLIANT/CRITICAL`; property-style loop over randomised AI outputs (seeded).
- **On failure:** verifier raises `InvariantViolation`; transaction rolled back; analysis `FAILED (INVARIANT_BREACH)`; `INVARIANT_BREACH` audit event.

## I3 — Every recorded violation has traceable evidence
- **Rule:** Each violation is a verified span (turn index, offsets, redacted excerpt) or an explicit absence record (turns checked, patterns required).
- **Why:** Reviewers must be able to see why a call was flagged; unverifiable LLM claims must not become records.
- **Enforced:** `violations` evidence `CHECK`; AI quotes verified as substrings before insert; policy engine constructs evidence structurally.
- **Tested:** insert a violation without evidence directly via SQL → rejected; AI finding with fabricated quote → dropped and counted; every violation in sample runs resolves to a transcript substring (or absence detail).
- **On failure:** DB error → finalise transaction fails → analysis FAILED.

## I4 — Risk scores stay within 0-100
- **Rule:** `risk_score` is NULL or an integer in [0,100].
- **Why:** Downstream thresholds and dashboards assume the range.
- **Enforced:** clamp in `risk.py`; verifier; `CHECK (risk_score BETWEEN 0 AND 100)`; `chk_score_level_pair`.
- **Tested:** boundaries (0 violations, 1, 100 simultaneous max-severity violations), randomised profiles; direct SQL insert of 101/−1 rejected.
- **On failure:** transaction rolled back, analysis FAILED.

## I5 — Invalid or malformed AI output is never accepted as compliant
- **Rule:** Output failing JSON/schema validation, or containing no verifiable evidence for claimed findings, never yields a clean AI result; analysis becomes PARTIAL with `ai_coverage=INVALID_OUTPUT`.
- **Why:** An LLM returning `{}` or prose must not read as "no violations".
- **Enforced:** Pydantic strict schema (extra fields forbidden); explicit "coverage" state; `chk_compliant_only_if_completed`.
- **Tested:** truncated JSON, wrong types, extra keys, empty object, prose, huge arrays, fenced markdown JSON, injection-influenced output.
- **On failure:** retry once; then PARTIAL → verdict NEEDS_REVIEW (or NON_COMPLIANT if deterministic violations exist).

## I6 — PII is redacted before any transcript reaches an external LLM
- **Rule:** The provider receives only text produced by the redaction service and passing the egress scan.
- **Why:** Prevents disclosure of customer data to a third party.
- **Enforced:** redaction at ingestion; `RedactedTranscript` type is the only accepted argument of `LLMProvider.evaluate`; egress guard re-scans and blocks (`EGRESS_BLOCKED`).
- **Tested:** spy provider records all outbound payloads for a PII-rich corpus (cards, Aadhaar, PAN, phones, emails, OTPs); assert none match detectors; attempt to bypass by calling provider with raw string → type/guard failure.
- **On failure:** call blocked, analysis PARTIAL, audit event; nothing sent.

## I7 — Failed or incomplete analysis is never marked compliant
- **Rule:** `COMPLIANT` ⇒ `status = COMPLETED`; FAILED ⇒ verdict `INCOMPLETE`, no score.
- **Why:** The most dangerous silent error in an audit system is "no result = pass".
- **Enforced:** DB `CHECK`s `chk_compliant_only_if_completed`, `chk_failed_not_scored`, `chk_nonterminal_no_verdict`; verdict logic in `risk.py`.
- **Tested:** kill worker mid-run, exhaust retries, inject DB error at finalise, LLM down → no COMPLIANT rows; SQL audit query returns 0 violating rows.
- **On failure:** DB rejects; job retries or goes DEAD with analysis FAILED.

## I8 — Every completed analysis has an auditable record
- **Rule:** Each terminal analysis has ≥ 1 audit row written in the same transaction.
- **Why:** Traceability of who/what/when for every result.
- **Enforced:** audit insert inside the finalise transaction; deferred constraint trigger at commit checking audit presence.
- **Tested:** force audit insert failure → analysis not committed; randomised run of N calls → `analyses_without_audit = 0`.
- **On failure:** transaction aborts; job retried.

## I9 — Reprocessing does not corrupt earlier results
- **Rule:** Prior analyses and violations are immutable; reprocess adds a version; a FAILED reprocess leaves `current_analysis_id` unchanged; incident `status`/notes are untouched.
- **Why:** Audit history must be reconstructable.
- **Enforced:** append-only version model; immutability triggers on terminal analyses and violations; incident upsert that never writes `status`; `UNIQUE(call_id, analysis_version)`.
- **Tested:** snapshot analysis v1 → reprocess (success, failure, concurrent double-reprocess) → v1 rows byte-identical; versions contiguous and unique; UPDATE on terminal row rejected.
- **On failure:** DB trigger rejects mutation; reprocess marked FAILED.

## I10 — Concurrent submissions preserve idempotency and consistency
- **Rule:** Under N parallel submissions (same and different calls) and multiple workers, no duplicate rows, no lost jobs, no job processed to two different final results.
- **Why:** Production traffic is concurrent.
- **Enforced:** unique constraints + `ON CONFLICT`; one-transaction ingestion; `SKIP LOCKED` leasing; finalise guarded by `WHERE status='RUNNING'` and lease ownership; `UNIQUE(analysis_id)` on jobs.
- **Tested:** 50 parallel identical POSTs → 1 call; 500 parallel distinct POSTs → 500 calls, 500 jobs, 0 duplicates; 4 worker processes drain queue → every analysis terminal exactly once; worker killed mid-job → lease expiry → single final result.
- **On failure:** constraint violation → handled as duplicate; deadlock → bounded retry; invariant SQL checks on `/system/invariants` flag any inconsistency.

## Runtime invariant audit queries (`GET /system/invariants`)
Each returns a count that must be 0: duplicate natural keys; COMPLIANT with non-COMPLETED status; scores out of range; violations without evidence; terminal analyses without audit rows; critical deterministic violations with verdict ≠ NON_COMPLIANT; calls whose `current_analysis_id` points to a FAILED analysis while an earlier good one exists; jobs LEASED past expiry.
