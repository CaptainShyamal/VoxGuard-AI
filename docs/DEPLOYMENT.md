# VoxGuard AI — Deployment

> Status: **plan**; Compose files exist but target code that is not yet implemented.

## 1. Local (default, zero credentials)
```bash
make run     # copies .env.example → .env if missing, builds, starts, seeds policies, ingests sample calls, prints summary
```
Services: `db` (PostgreSQL 16, local), `migrate` (one-shot `alembic upgrade head`), `api` (:8000), `worker`, `frontend` (:8080). With no `GROQ_API_KEY`, AI policies cannot run: calls complete as **PARTIAL / NEEDS_REVIEW** (never compliant) and the dashboard shows the degraded-AI banner. Set the key in `.env` for full evaluation. Target: ready within 3 minutes on a clean machine (to be measured).

## 2. Supabase
1. Create a project; note the pooler (transaction mode, port 6543) and direct (5432) connection strings.
2. `.env`: set `DATABASE_URL` to the pooler string (`postgresql+psycopg://…`) and `MIGRATION_DATABASE_URL` to the direct string.
3. Run migrations with the direct URL: `docker compose run --rm migrate`.
4. Enable RLS (deny-all) on all tables unless intentionally exposing PostgREST.
5. Create an application role with `INSERT/SELECT` (and limited `UPDATE` on `calls.current_analysis_id`, analyses/jobs/incidents/policies as needed) but **no** `UPDATE/DELETE` on `audit_logs`, `violations`.
6. Check plan storage/connection limits against [DATABASE_SCHEMA.md §5](DATABASE_SCHEMA.md#5-data-volume-assumptions-to-measure).
Driver is configured without server-side prepared statements for transaction-pooler compatibility.

## 3. Configuration reference
All settings are environment variables listed with defaults in `.env.example`: database URLs and pool sizes, `LLM_*`, `GROQ_*`, `WORKER_CONCURRENCY`, `JOB_MAX_ATTEMPTS`, `JOB_LEASE_SECONDS`, transcript limits, API keys, CORS. The app fails fast at startup on missing/invalid required settings (Pydantic Settings) and refuses to start with default `change-me-*` keys when `APP_ENV=production`.

## 4. Scaling workers
Workers are stateless: scale with `docker compose up --scale worker=N`. Constraint: `Σ(processes × pool)` ≤ database/pooler connection limit; LLM calls are additionally capped by `LLM_MAX_CONCURRENCY` per worker, so total LLM concurrency = workers × that value and must respect the Groq account's rate limits.

## 5. Operations
- **Health:** `/health/live`, `/health/ready`; Compose healthchecks use them.
- **Monitoring:** dashboard "System" page and `/system/status`; alert on oldest-queued age, DEAD jobs, `INVARIANT_BREACH` events, LLM error rate.
- **Backups:** managed (Supabase) or `pg_dump` schedule; audit logs included.
- **Migrations:** forward-only in production; each migration has a tested downgrade for development. Never edit applied migrations.
- **Rollback:** redeploy previous image tag; schema changes are additive within a release.
- **Reproducibility:** `requirements.txt` is a full `pip freeze` of `requirements.in`; `frontend/package-lock.json` committed; images pinned to version tags (digest pinning recommended for production).

## 6. Production checklist (not satisfied by v1)
SSO/RBAC instead of static keys; TLS termination and rate limiting at a reverse proxy; secret manager; retention/archival policy; partitioning; log shipping; DR drills.
