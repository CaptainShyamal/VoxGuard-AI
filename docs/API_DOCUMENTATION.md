# VoxGuard AI — API Documentation

Base path `/api/v1`. JSON only. OpenAPI/Swagger UI will be served at `/docs` by FastAPI. Authentication: header `X-API-Key`. Ingest endpoints require `INGEST_API_KEY`; all read/management endpoints require `DASHBOARD_API_KEY`. `/health/*` is unauthenticated. Every response carries `X-Request-ID`.

**Error format:** `{"error":{"code":"VALIDATION_ERROR","message":"…","details":[…],"request_id":"…"}}`

## 1. Calls

### `POST /calls` — submit a transcript (idempotent)
```json
{
  "source_system": "voice-platform-a",
  "external_call_id": "CALL-2026-000123",
  "agent_id": "agent-17",
  "customer_ref": "cust-anon-8841",
  "started_at": "2026-01-15T10:00:00Z",
  "duration_seconds": 312,
  "turns": [
    {"speaker": "agent", "text": "This call may be recorded…", "offset_seconds": 0},
    {"speaker": "customer", "text": "…"}
  ]
}
```
| Status | Meaning |
|---|---|
| `202` | New call stored; analysis queued. Body: `{"call_id","analysis_id","status":"PENDING","duplicate":false}` |
| `200` | Duplicate with identical content; existing ids returned, `"duplicate":true`; nothing created |
| `409` | Same `(source_system, external_call_id)` but different content hash |
| `413` | Body/turns/characters exceed limits |
| `422` | Invalid: empty `turns`, no agent turn, empty text, unknown speaker, bad timestamp |
| `401` / `503` | Bad key / database unavailable (nothing stored) |

Validation: `turns` 1-2000; total chars ≤ `MAX_TRANSCRIPT_CHARS`; speakers normalised from `agent|customer|system` (and configured aliases). Empty or whitespace-only transcripts are rejected, not stored.

### `POST /calls/batch`
Up to 100 items; response `200` with per-item `{index, status, call_id?, duplicate?, error?}`. Each item is its own transaction (one bad item does not affect others).

### `GET /calls`
Query: `from`, `to`, `verdict`, `risk_level`, `status`, `agent_id`, `q` (external id prefix), `needs_attention=true`, `is_demo` (`true`/`false`), `sort` (`started_at|risk_score`), `order`, `limit` (≤200), `cursor` (keyset). Returns `{items:[{call_id, external_call_id, agent_id, is_demo, started_at, duration_seconds, status, verdict, ai_evaluation_status, risk_score, risk_level, score_is_lower_bound, violation_count}], next_cursor}`.

### `GET /calls/{call_id}`
Responses expose `ai_evaluation_status` derived from `ai_coverage`: `FULL`→`COMPLETED`, `NOT_REQUIRED`→`SKIPPED`, `UNAVAILABLE`→`UNAVAILABLE`, `TIMEOUT`/`INVALID_OUTPUT`/`EGRESS_BLOCKED`→`FAILED`. Also includes `invariant_results` and `is_demo`.
Call metadata, redacted transcript, current analysis with violations (evidence offsets), score breakdown (`p_i` per violation), open incident id.

### `GET /calls/{call_id}/analyses`
All versions (newest first) with status, verdict, score, `ai_coverage`, policy snapshot, timings.

### `POST /calls/{call_id}/reprocess`
Body `{"reason":"…"}`. Creates analysis version n+1 + job (`202`). Only one non-terminal analysis per call at a time: a second request while one is pending returns `409 REPROCESS_IN_PROGRESS`.

## 2. Policies
- `GET /policies?category=&rule_type=&enabled=`
- `GET /policies/{policy_key}` — all versions.
- `POST /policies` — new key, version 1. Body validated per `rule_type` (regex compile, length limits, ReDoS screen); `422` with the offending field on failure.
- `POST /policies/{policy_key}/versions` — new immutable version; the previous version is disabled in the same transaction.
- `PATCH /policies/{policy_id}` — body `{"enabled": bool}` only.
- `POST /policies/validate` — dry-run: validate a definition and (optionally) test it against a supplied transcript without storing anything.
Policy changes never alter existing analyses; use reprocess to re-evaluate.

## 3. Violations
`GET /violations?policy_key=&category=&severity=&source=&review_status=&from=&to=&limit=&cursor=` → violations with call link and evidence.

## 4. Incidents
- `GET /incidents?status=&severity=&assignee=&from=&to=`
- `GET /incidents/{id}` — incident with call link and full `incident_events` history.
- `POST /incidents/{id}/notes` — `{"note": "…"}` appends a `NOTE_ADDED` event.
- `PATCH /incidents/{id}` — `{"status","assignee","resolution_notes"}`; resolving requires notes. Valid transitions: OPEN → INVESTIGATING → RESOLVED | FALSE_POSITIVE; OPEN → RESOLVED | FALSE_POSITIVE; RESOLVED/FALSE_POSITIVE → OPEN (reopen). Invalid → `409`.

## 5. Analytics (all computed from stored data)
- `GET /analytics/summary?from=&to=&is_demo=` — totals (`total_calls`, `processed_calls`, `pending_calls`, `partial_calls`, `failed_calls`), verdict counts, `needing_attention_calls` (distinct calls in `PARTIAL`, `FAILED`, `NEEDS_REVIEW`, or unanalysed state), `open_incidents`, `critical_incidents`, `compliance_rate`, `compliance_rate_denominator` (`"COMPLETED_CALLS"`), average/p95 risk score, `latency_p50_ms`, `latency_p95_ms`, `degraded_ai_calls`.
  - **Compliance rate definition:** `compliance_rate = compliant_calls ÷ completed_calls` where denominator is calls whose current analysis reached `status = 'COMPLETED'`. When `completed_calls == 0` (e.g., all analyses are `PARTIAL` or `FAILED`), `compliance_rate` is `null` (rendered in the UI as **Not scored**). `PARTIAL` and `FAILED` analyses are never counted as compliant and never silently deflate or inflate completed compliance.
- `GET /analytics/timeseries?metric=calls|violations|risk_avg&interval=hour|day&from=&to=&is_demo=&agent_id=`
- `GET /analytics/by-category?from=&to=&is_demo=&agent_id=`, `GET /analytics/risk-distribution?from=&to=&is_demo=`, `GET /analytics/agents?limit=&min_calls=&from=&to=&is_demo=`
- `GET /analytics/export?format=csv&…` — CSV of the filtered call list.

## 6. System
- `GET /health/live` — process up. `GET /health/ready` — DB reachable and migrations at head.
- `GET /system/status` — API status, DB connectivity + version + `database_source` (`local` | `supabase` | `external`), queue depth, oldest queued age, jobs by status, analyses by status, LLM provider state (`healthy` / `unconfigured` / `disabled` / `auth_error` / `rate_limited` / `degraded` / `unreachable`), recent error rate, measured end-to-end latency percentiles over finished analyses, and up to 20 recent failed/degraded evaluations.
- `GET /system/invariants` — runs the audit queries from INVARIANTS.md; each count should be 0.
- `GET /audit-logs?call_id=&event_type=&from=&to=&limit=&cursor=`

## 7. Idempotency & concurrency semantics
Identity is the body's `(source_system, external_call_id)`; clients need no extra header. Safe to retry any `POST /calls` that returned a network error, timeout or 5xx.
