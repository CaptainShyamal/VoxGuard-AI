# VoxGuard AI — Testing Strategy

> Status: **plan**. No tests exist yet. Acceptance criteria below are targets the implementation must meet; none has been run.

## 1. Layout and tooling
`pytest` + `pytest-asyncio`. Integration/DB/API tests run against a real PostgreSQL (the Compose `db` service) — **SQLite is not used**, because constraints, `ON CONFLICT`, triggers and `SKIP LOCKED` are part of what is being verified. LLM tests use a `FakeProvider` (scripted responses, delays, failures) and a `SpyProvider` (records outbound payloads); the real Groq API is used only in an opt-in marker (`-m live_llm`) and never in default CI.

```
tests/
  unit/          preprocessing, pii, policy_engine, risk, schemas, ai_evaluator (fake provider)
  integration/   ingestion + worker + DB end to end
  api/           HTTP contract, auth, error format
  db/            constraints, triggers, immutability, migrations up/down
  invariants/    I1-I10 (marker: invariant)
  adversarial/   prompt injection, malformed AI, hostile regex/input
  performance/   load harness smoke tests (full runs via scripts/benchmark.py)
```
Markers: `invariant`, `slow`, `live_llm`. Seeds are fixed for any randomised test.

## 2. Test matrix

| ID | Area | Scenario | Expected outcome / acceptance criterion |
|---|---|---|---|
| U-01 | Preprocessing | Unicode confusables, control chars, mixed-case speakers | Canonical turns; speakers mapped; idempotent (`normalise(normalise(x)) == normalise(x)`) |
| U-02 | Preprocessing | Empty transcript, no agent turn, empty text turns | `ValidationError`; nothing persisted |
| U-03 | Preprocessing | Very long transcript (at limit, limit + 1) | At limit accepted; +1 → 413/422; processing time within configured budget |
| U-04 | PII | Cards (Luhn valid/invalid), Aadhaar (Verhoeff), PAN, phone, email, OTP/CVV context, spoken digits | Valid entities redacted to typed tokens; invalid checksums not flagged; recall/precision on the test corpus **reported** (no pre-set claim) |
| U-05 | PII | Redaction idempotence; tokens stable per value within a call | `redact(redact(x)) == redact(x)` |
| U-06 | Policy engine | Each rule type: positive, negative, boundary (window edges), case/Unicode variants | Exact expected violations with correct offsets |
| U-07 | Policy engine | Disclosure after trigger window; escalation within N agent turns | Boundary N passes, N+1 violates |
| U-08 | Policy engine | Policy generalisation: new policy added via API, no code change | Detected without redeploy |
| U-09 | Risk | Worked examples A-G from DESIGN_DECISIONS | Exact integers 54, 90, 50, 26, 96, 0, NULL |
| U-10 | Risk | Seeded random violation sets (≥ 10,000) incl. 100 critical | `0 ≤ score ≤ 100`; monotone when adding a violation; level matches thresholds |
| U-11 | AI | Valid response; evidence quote verified | Violation stored as `source=AI` |
| U-12 | AI | Malformed: truncated JSON, wrong types, extra keys, `{}`, prose, markdown-fenced JSON | `ai_coverage=INVALID_OUTPUT`, analysis PARTIAL, never COMPLIANT |
| U-13 | AI | Fabricated quote not in transcript | Finding dropped, counted in `llm_findings` |
| U-14 | AI | Timeout, 5xx, 429, no API key | One retry; `TIMEOUT`/`UNAVAILABLE`; PARTIAL; deterministic violations preserved |
| U-15 | AI | Provider returns severity above policy `max_severity` | Capped |
| A-01 | API | Auth missing/wrong key per route class | 401; `/health/*` open |
| A-02 | API | Contract: 202/200/409/413/422 for `POST /calls` | Matches API_DOCUMENTATION |
| A-03 | API | Filters, keyset pagination stable under concurrent inserts | No duplicates/gaps across pages |
| A-04 | API | Incident transitions valid/invalid | 200 / 409 |
| D-01 | DB | Direct SQL inserts violating every `CHECK`, unique and FK | Rejected |
| D-02 | DB | UPDATE/DELETE on `audit_logs`, terminal `call_analyses`, `violations`, policy definition | Rejected by trigger |
| D-04 | DB | `incident_events` UPDATE/DELETE | Rejected by trigger |
| D-03 | DB | Alembic upgrade → downgrade → upgrade on empty DB | Succeeds; schema equals models |
| I-01…I-10 | Invariants | Per INVARIANTS.md | All pass; `/system/invariants` all 0 |
| C-01 | Concurrency | 50 parallel identical POSTs | Exactly 1 call/analysis/job; 1×202 + 49×200 |
| C-02 | Concurrency | 500 parallel distinct POSTs | 500 calls, 500 jobs, 0 errors other than explicit 503s |
| C-03 | Concurrency | 4 worker processes, 2,000 queued jobs | Each analysis terminal exactly once; no duplicate violations |
| C-04 | Concurrency | `kill -9` a worker mid-job | Lease expires; job completed once by another worker; no COMPLIANT on incomplete |
| C-05 | Concurrency | Two simultaneous reprocess requests | One 202, one 409; versions contiguous |
| F-01 | Failure | DB error injected at each step of finalise | Whole transaction rolled back; retry succeeds; no partial rows |
| F-02 | Failure | Job attempts exhausted | Job DEAD; analysis FAILED/INCOMPLETE; audit row |
| R-01 | Reprocess | Reprocess after policy change; failed reprocess | v1 unchanged; failed reprocess keeps previous `current_analysis_id` |
| S-01 | Security | Injection strings in transcript, SQL metacharacters, `<script>` text | No behaviour change; escaped in UI |
| S-02 | Security | Built frontend bundle and repo scanned for key patterns | None found |
| P-01 | Performance | Load harness smoke (e.g. 500 calls, deterministic mode) | Completes with 0 errors; metrics file produced (acceptance of numbers is in BENCHMARK_REPORT) |
| E-01 | Evaluation | `data/sample_calls.json` | Each fixture meets its `expected` block (LLM-required fixture checked only with LLM enabled; in deterministic-only mode it must be `NEEDS_REVIEW`) |
| G-01 | Generalisation | Out-of-sample transcripts generated by `simulation/` with a different seed and paraphrased violations | Reported precision/recall per category; no lookup of fixture ids anywhere in `src/` (enforced by a test that greps `src/` for fixture ids) |

## 3. Frontend tests
Vitest + component tests for loading/error/empty states, filter-to-query-param mapping, evidence highlight offset rendering, and the degraded-LLM banner. Mock only the HTTP layer in tests; the application has no mock data path.

## 4. CI gates (planned)
Lint/type-check, unit + integration + invariant suites on every push, coverage report (no coverage % claimed until measured), dependency freeze check (`pip install -r requirements.txt` in clean container), secret scan.
