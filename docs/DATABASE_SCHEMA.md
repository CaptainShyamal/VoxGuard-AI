# VoxGuard AI — Database Schema (PostgreSQL 16 / Supabase)

> Status: **design**. Alembic migrations will implement exactly this schema; deviations must update this file.

## 1. Relationships

```mermaid
erDiagram
  calls ||--o{ call_analyses : "has versions"
  calls ||--o| call_analyses : "current_analysis_id"
  call_analyses ||--o{ violations : produces
  policies ||--o{ violations : "triggered by"
  scoring_profiles ||--o{ call_analyses : "scored with"
  calls ||--o| incidents : "at most one"
  incidents ||--o{ incident_events : "history"
  call_analyses ||--o{ processing_jobs : "executed by"
  calls ||--o{ audit_logs : traced
```

## 2. Enumerations (PostgreSQL `ENUM` or `TEXT` + `CHECK`)

| Name | Values |
|---|---|
| `analysis_status` | `PENDING`, `RUNNING`, `COMPLETED`, `PARTIAL`, `FAILED` |
| `verdict` | `COMPLIANT`, `NON_COMPLIANT`, `NEEDS_REVIEW`, `INCOMPLETE` |
| `risk_level` | `LOW`, `MEDIUM`, `HIGH`, `CRITICAL` |
| `severity` | `LOW`, `MEDIUM`, `HIGH`, `CRITICAL` |
| `rule_type` | `PATTERN_FORBIDDEN`, `DISCLOSURE_REQUIRED`, `ESCALATION_REQUIRED`, `PII_DISCLOSURE`, `AI_CONTEXTUAL` |
| `ai_coverage` | `NOT_REQUIRED`, `FULL`, `TIMEOUT`, `UNAVAILABLE`, `INVALID_OUTPUT`, `EGRESS_BLOCKED` |
| `job_status` | `QUEUED`, `LEASED`, `SUCCEEDED`, `FAILED`, `DEAD` |
| `incident_status` | `OPEN`, `INVESTIGATING`, `RESOLVED`, `FALSE_POSITIVE` |

## 3. Tables

### 3.1 `calls`
Stores the **redacted** canonical transcript. Raw text is not stored by default.

| Column | Type | Constraints / notes |
|---|---|---|
| `id` | `uuid` | **PK**, default `gen_random_uuid()` |
| `source_system` | `text` | NOT NULL, length 1-64 |
| `external_call_id` | `text` | NOT NULL, length 1-128 |
| `content_hash` | `char(64)` | NOT NULL; hex HMAC-SHA256 (server secret) of canonical redacted payload |
| `agent_id` | `text` | NOT NULL |
| `customer_ref` | `text` | NULL; anonymised/pseudonymous customer identifier supplied by upstream (never a name, phone or account number; passed through PII detection) |
| `is_demo` | `boolean` | NOT NULL default false; true for simulator/demo records so the UI can label them |
| `started_at` | `timestamptz` | NOT NULL; `CHECK (started_at <= now() + interval '1 day')` |
| `duration_seconds` | `integer` | NULL or `>= 0` |
| `turn_count` | `integer` | NOT NULL, `CHECK (turn_count BETWEEN 1 AND 2000)` |
| `transcript` | `jsonb` | NOT NULL; array of `{idx, speaker, text}` (redacted) |
| `pii_summary` | `jsonb` | NOT NULL default `{}`; counts per entity type and token spans, never values |
| `current_analysis_id` | `uuid` | NULL, **FK → call_analyses(id)** `DEFERRABLE INITIALLY DEFERRED` |
| `created_at` | `timestamptz` | NOT NULL default `now()` |

- **Unique:** `UNIQUE (source_system, external_call_id)` — the idempotency key.
- **Indexes:** `(started_at DESC, id)`, `(agent_id, started_at DESC)`, `(current_analysis_id)`.
- **Idempotent insert:** `INSERT … ON CONFLICT (source_system, external_call_id) DO NOTHING RETURNING id`; on no row, `SELECT` existing and compare `content_hash`.

### 3.2 `call_analyses` (append-only versions)

| Column | Type | Constraints / notes |
|---|---|---|
| `id` | `uuid` | **PK** |
| `call_id` | `uuid` | NOT NULL, **FK → calls(id)** `ON DELETE RESTRICT` |
| `analysis_version` | `integer` | NOT NULL `CHECK (>= 1)` |
| `trigger` | `text` | NOT NULL, `CHECK IN ('INGEST','REPROCESS','POLICY_CHANGE')` |
| `status` | `analysis_status` | NOT NULL default `PENDING` |
| `verdict` | `verdict` | NULL until terminal |
| `risk_score` | `smallint` | NULL or `CHECK (risk_score BETWEEN 0 AND 100)` |
| `risk_level` | `risk_level` | NULL when score NULL |
| `score_is_lower_bound` | `boolean` | NOT NULL default false (true when AI coverage missing but deterministic violations exist) |
| `ai_coverage` | `ai_coverage` | NOT NULL default `NOT_REQUIRED` |
| `scoring_profile_id` | `uuid` | NOT NULL, FK → `scoring_profiles(id)` |
| `policy_snapshot` | `jsonb` | NOT NULL; list of `{policy_id, policy_key, version}` evaluated |
| `policy_set_hash` | `char(64)` | NOT NULL |
| `llm_provider`, `llm_model`, `llm_prompt_version` | `text` | NULL |
| `llm_latency_ms` | `integer` | NULL, `>= 0` |
| `invariant_results` | `jsonb` | NULL until finalised; list of `{invariant, passed, detail}` from the verifier, shown on Call Details |
| `llm_findings` | `jsonb` | NULL; schema-validated findings incl. rejected-quote counts (no raw transcript) |
| `error_code`, `error_detail` | `text` | NULL; required when status is `FAILED` |
| `requested_by` | `text` | NOT NULL (`system` or operator id) |
| `created_at`, `started_at`, `finished_at` | `timestamptz` | `created_at` NOT NULL default `now()` |

- **Unique:** `UNIQUE (call_id, analysis_version)`; `UNIQUE (id, call_id)` (target for composite FK from `violations`).
- **Checks:**
  - `chk_terminal_has_finished`: `status IN ('COMPLETED','PARTIAL','FAILED') ⇔ finished_at IS NOT NULL`.
  - `chk_compliant_only_if_completed`: `verdict <> 'COMPLIANT' OR status = 'COMPLETED'`.
  - `chk_failed_not_scored`: `status <> 'FAILED' OR (risk_score IS NULL AND verdict = 'INCOMPLETE')`.
  - `chk_failed_has_error`: `status <> 'FAILED' OR error_code IS NOT NULL`.
  - `chk_score_level_pair`: `(risk_score IS NULL) = (risk_level IS NULL)`.
  - `chk_nonterminal_no_verdict`: `status IN ('PENDING','RUNNING') ⇒ verdict IS NULL`.
- **Immutability:** a trigger rejects `UPDATE` once `status` is terminal.
- **Indexes:** `(call_id, analysis_version DESC)`, `(status, created_at)`, `(verdict, finished_at DESC)`, `(risk_level, finished_at DESC)`.
- **Deferred constraint trigger (invariant 8):** at commit, any analysis that is terminal must have ≥ 1 `audit_logs` row with `event_type IN ('ANALYSIS_COMPLETED','ANALYSIS_PARTIAL','ANALYSIS_FAILED')`.

### 3.3 `policies` (immutable versions)

| Column | Type | Constraints / notes |
|---|---|---|
| `id` | `uuid` | **PK** |
| `policy_key` | `text` | NOT NULL, e.g. `FIN-GUARANTEE-001` |
| `version` | `integer` | NOT NULL `CHECK (>= 1)` |
| `name` | `text` | NOT NULL |
| `description` | `text` | NOT NULL DEFAULT `''` |
| `category` | `text` | NOT NULL, `CHECK` in the 8 categories |
| `severity` | `severity` | NOT NULL |
| `rule_type` | `rule_type` | NOT NULL |
| `is_critical` | `boolean` | NOT NULL default false; deterministic critical rules are authoritative |
| `definition` | `jsonb` | NOT NULL; validated by Pydantic per `rule_type` (regexes compiled and length-limited at write time) |
| `enabled` | `boolean` | NOT NULL default true |
| `content_hash` | `char(64)` | NOT NULL |
| `created_by`, `created_at` | `text`, `timestamptz` | NOT NULL |

- **Unique:** `UNIQUE (policy_key, version)`; partial unique `UNIQUE (policy_key) WHERE enabled` (one active version per key).
- **Checks:** `is_critical ⇒ rule_type <> 'AI_CONTEXTUAL'` (an LLM rule can never be "authoritative critical"); `is_critical ⇒ severity = 'CRITICAL'`.
- **Immutability:** trigger forbids changing `definition`, `severity`, `rule_type`, `is_critical`; only `enabled` may change. Edits create `version + 1`.
- **Index:** `(category)`, `(enabled, rule_type)`.

### 3.4 `scoring_profiles`

| Column | Type | Notes |
|---|---|---|
| `id` | `uuid` PK | |
| `version` | `integer` UNIQUE | |
| `severity_values` | `jsonb` | each value in [0,1], monotone LOW<MEDIUM<HIGH<CRITICAL (validated) |
| `category_weights` | `jsonb` | each in (0,1] |
| `thresholds`, `score_floors` | `jsonb` | e.g. `{"MEDIUM":25,"HIGH":50,"CRITICAL":75}` |
| `ai_confidence_threshold` | `numeric(3,2)` | in [0,1] |
| `is_active` | `boolean` | partial unique: at most one active |
| `created_at` | `timestamptz` | |

### 3.5 `violations`

| Column | Type | Constraints / notes |
|---|---|---|
| `id` | `uuid` | **PK** |
| `analysis_id` | `uuid` | NOT NULL |
| `call_id` | `uuid` | NOT NULL; **composite FK `(analysis_id, call_id)` → `call_analyses(id, call_id)`** `ON DELETE RESTRICT` guarantees consistency |
| `policy_id` | `uuid` | NOT NULL, FK → `policies(id)` |
| `source` | `text` | NOT NULL `CHECK IN ('DETERMINISTIC','AI')` |
| `category`, `severity` | | NOT NULL (copied from policy at analysis time) |
| `confidence` | `numeric(4,3)` | NOT NULL `CHECK (confidence BETWEEN 0 AND 1)`; `source='DETERMINISTIC' ⇒ confidence = 1` |
| `review_status` | `text` | NOT NULL `CHECK IN ('CONFIRMED','NEEDS_REVIEW')` |
| `description` | `text` | NOT NULL |
| `evidence_type` | `text` | NOT NULL `CHECK IN ('SPAN','ABSENCE')` |
| `evidence_turn_index` | `integer` | `>= 0`; |
| `evidence_start`, `evidence_end` | `integer` | character offsets in that turn's redacted text; `end > start` |
| `evidence_text` | `text` | redacted excerpt, NOT NULL when SPAN |
| `evidence_detail` | `jsonb` | e.g. `{"checked_turns":[0,1,2],"required_patterns":[…]}` for ABSENCE; trigger window for escalation |
| `created_at` | `timestamptz` | NOT NULL default `now()` |

- **Evidence check (invariant 3):** `CHECK ((evidence_type='SPAN' AND evidence_turn_index IS NOT NULL AND evidence_start IS NOT NULL AND evidence_end > evidence_start AND length(evidence_text) > 0) OR (evidence_type='ABSENCE' AND evidence_detail IS NOT NULL AND evidence_detail ? 'checked_turns'))`.
- **Unique:** `UNIQUE (analysis_id, policy_id, COALESCE(evidence_turn_index,-1), COALESCE(evidence_start,-1), COALESCE(evidence_end,-1))` (unique expression index) — prevents duplicate violations on re-run of the same analysis.
- **Immutability:** insert-only (trigger blocks `UPDATE`/`DELETE`).
- **Indexes:** `(analysis_id)`, `(call_id)`, `(policy_id, created_at DESC)`, `(category, severity, created_at DESC)`.
- A rejected AI finding (unverifiable quote) is **not** stored as a violation; it is counted in `call_analyses.llm_findings`.

### 3.6 `incidents`

| Column | Type | Constraints / notes |
|---|---|---|
| `id` | `uuid` | **PK** |
| `call_id` | `uuid` | NOT NULL **UNIQUE**, FK → `calls(id)` — at most one incident per call |
| `first_analysis_id`, `latest_analysis_id` | `uuid` | NOT NULL, FK → `call_analyses(id)` |
| `severity` | `severity` | NOT NULL; max over latest violations |
| `status` | `incident_status` | NOT NULL default `OPEN` |
| `assignee` | `text` | NULL |
| `resolution_notes` | `text` | NULL; required when status is `RESOLVED` or `FALSE_POSITIVE` |
| `opened_at`, `updated_at` | `timestamptz` | NOT NULL |
| `resolved_at` | `timestamptz` | `CHECK ((status IN ('RESOLVED','FALSE_POSITIVE')) = (resolved_at IS NOT NULL))` |

Creation: `INSERT … ON CONFLICT (call_id) DO UPDATE SET latest_analysis_id = EXCLUDED.latest_analysis_id, severity = EXCLUDED.severity, updated_at = now()` (never touches `status`, so reprocessing cannot reopen or corrupt operator decisions).
**Indexes:** `(status, severity, opened_at DESC)`, `(assignee, status)`.

### 3.6b `incident_events` (append-only incident history)

| Column | Type | Notes |
|---|---|---|
| `id` | `bigint` identity **PK** | |
| `incident_id` | `uuid` | NOT NULL FK → `incidents(id)` ON DELETE RESTRICT |
| `event_type` | `text` | `CREATED`, `STATUS_CHANGED`, `NOTE_ADDED`, `ASSIGNED`, `LINKED_ANALYSIS` |
| `from_status`, `to_status` | `incident_status` | NULL unless status change |
| `note` | `text` | NULL; required for `NOTE_ADDED` and for transitions to RESOLVED/FALSE_POSITIVE |
| `actor` | `text` | NOT NULL |
| `created_at` | `timestamptz` | NOT NULL default `now()` |

Insert-only (UPDATE/DELETE blocked by trigger). **Index:** `(incident_id, id)`.

### 3.7 `audit_logs` (append-only)

| Column | Type | Notes |
|---|---|---|
| `id` | `bigint` identity **PK** | monotonic ordering |
| `occurred_at` | `timestamptz` NOT NULL default `now()` | |
| `event_type` | `text` NOT NULL | e.g. `CALL_INGESTED`, `DUPLICATE_SUBMISSION`, `INGEST_REJECTED`, `ANALYSIS_STARTED`, `ANALYSIS_COMPLETED`, `ANALYSIS_PARTIAL`, `ANALYSIS_FAILED`, `INVARIANT_BREACH`, `REPROCESS_REQUESTED`, `POLICY_CREATED`, `POLICY_TOGGLED`, `INCIDENT_STATUS_CHANGED` |
| `entity_type` | `text` NOT NULL | |
| `entity_id` | `uuid` NULL | NULL only for rejected ingests |
| `call_id` | `uuid` NULL | FK → `calls(id)`; indexed for trace queries |
| `actor` | `text` NOT NULL | `system`, `api:ingest`, operator id |
| `request_id` | `text` NULL | correlation id |
| `details` | `jsonb` NOT NULL default `{}` | metadata only: ids, counts, hashes, error codes; never transcript text or PII |

**Indexes:** `(call_id, id)`, `(event_type, occurred_at DESC)`, `(entity_type, entity_id)`.
**Immutability:** `BEFORE UPDATE OR DELETE` and `BEFORE TRUNCATE` triggers raise an exception; the application role has no `UPDATE`/`DELETE` grant. A database superuser can still bypass this; hash-chaining is a documented non-goal for v1.

### 3.8 `processing_jobs` (Postgres-backed queue)

| Column | Type | Constraints / notes |
|---|---|---|
| `id` | `uuid` | **PK** |
| `call_id` | `uuid` | NOT NULL FK → `calls(id)` |
| `analysis_id` | `uuid` | NOT NULL **UNIQUE** FK → `call_analyses(id)` — one job per analysis |
| `status` | `job_status` | NOT NULL default `QUEUED` |
| `attempts` | `integer` | NOT NULL default 0, `CHECK (attempts <= max_attempts)` |
| `max_attempts` | `integer` | NOT NULL default 3 |
| `available_at` | `timestamptz` | NOT NULL default `now()`; retry backoff |
| `locked_by` | `text` | NULL |
| `lease_expires_at` | `timestamptz` | `CHECK ((status='LEASED') = (lease_expires_at IS NOT NULL))` |
| `last_error` | `text` | NULL |
| `created_at`, `updated_at` | `timestamptz` | |

**Lease query:** `SELECT id … WHERE status='QUEUED' AND available_at <= now() ORDER BY available_at, created_at FOR UPDATE SKIP LOCKED LIMIT n`.
**Indexes:** partial `(available_at, created_at) WHERE status='QUEUED'`, partial `(lease_expires_at) WHERE status='LEASED'`, `(call_id)`.

## 4. Connection pooling (Supabase)

- The running app connects through the Supabase **transaction pooler (port 6543)**. This mode does not support session-level features: the driver is configured with `prepare_threshold=None` (no server-side prepared statements) and the code uses **no session advisory locks**. `SKIP LOCKED` and row locks are transaction-scoped and therefore safe.
- Alembic uses the **direct connection (5432)** via `MIGRATION_DATABASE_URL`.
- SQLAlchemy pool: `DB_POOL_SIZE` + `DB_MAX_OVERFLOW` per process, sized so `(api + worker processes) × (pool + overflow)` stays below the pooler's client limit (verify the plan's limits).
- If Supabase PostgREST/RLS is not used, enable RLS with no policies on all tables (deny-all for the `anon` role) so the public API cannot read them.

## 5. Data volume (assumptions to measure)

At 100,000 calls/day the system adds ≈ 36.5 M `calls` rows/year plus analyses, violations and audit rows. Assuming (unmeasured) ≈ 6 KB per redacted transcript, `calls` alone grows ≈ 0.6 GB/day. This exceeds small hosted-tier storage limits (check current Supabase plan limits), so full-scale runs need a larger plan or self-hosted PostgreSQL. Planned remediation at scale: monthly range partitioning on `created_at`/`started_at`, transcript archival to object storage after a retention window, and read replicas for analytics.
