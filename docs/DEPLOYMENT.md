# VoxGuard AI — Deployment

> Status: **Verified** on Docker Compose (PostgreSQL 16.6) and Supabase managed PostgreSQL 17.12 (pooler).

## 1. Local (default, zero credentials)
```bash
cp .env.example .env   # if .env does not exist yet
make run               # builds images, starts db+migrate+api+worker+frontend, seeds policies, runs 12 demo scenarios
```
Wait for services on `http://localhost:8080` (SPA + nginx proxy for `/api/` and `/health/`, non-root UID 101) and `http://localhost:8000/docs` (FastAPI non-root UID 10001). With empty `GROQ_API_KEY`, AI policies cannot run: `llm_status` reports `unconfigured`, affected calls complete as **PARTIAL / NEEDS_REVIEW** (never compliant), and the dashboard displays the degraded-AI notice banner. Clean-clone build/up with cached base images takes ~23–116s (under 3 minutes).

Note on `.env` syntax: Docker Compose `env_file:` treats inline `#` after values on the same line as part of the value literal. Put comments on their own `#` lines above variables (as structured in `.env.example`).

Note for Windows: on Windows without POSIX `make` on `PATH`, run the equivalent commands in [README.md](../README.md) (`docker compose up -d --build --wait`, `docker compose exec -T api ...`).

## 2. Supabase
1. Create a project and retrieve the **Transaction pooler** string (port `6543`, e.g. `aws-1-<region>.pooler.supabase.com`) and the **Direct connection** string (port `5432`).
   - If your network lacks IPv6 connectivity and Supabase's `db.<project-ref>.supabase.co` direct hostname fails (AAAA-only), use the **Session pooler** hostname on port `5432` for `MIGRATION_DATABASE_URL`.
2. In `.env`, set `DATABASE_URL` (scheme `postgresql+psycopg://`, port `6543`) and `MIGRATION_DATABASE_URL` (port `5432`), URL-encoding any special characters (`@ : / # ?`) in the password.
3. Verify connectivity and pooler compatibility before migrating: `python scripts/check_db.py` (or inside container).
4. Run migrations against `MIGRATION_DATABASE_URL`: `docker compose run --rm migrate` (runs `alembic upgrade head`, creating all 9 tables, constraints, triggers, and enabling deny-all Row-Level Security on every table).
5. Seed initial scoring profile and default policies: `docker compose exec -T api python scripts/seed_policies.py data/policies.default.json`.
6. The psycopg engine configures `prepare_threshold=None` to disable server-side prepared statements for PgBouncer/Supavisor transaction-pooler compatibility, while preserving `SKIP LOCKED` leasing inside transactions.

## 3. Configuration reference
All settings are environment variables documented in `.env.example`: database URLs and pool sizes, `LLM_*`, `GROQ_*`, `WORKER_CONCURRENCY`, `JOB_MAX_ATTEMPTS`, `JOB_LEASE_SECONDS`, transcript limits, `INGEST_API_KEY`, `DASHBOARD_API_KEY`, `HMAC_SECRET`, `CORS_ORIGINS`. The app validates config via Pydantic Settings on boot and refuses to start with default `change-me-*` keys when `APP_ENV=production`.

## 4. Scaling workers
Workers are stateless: scale with `docker compose up --scale worker=N`. Constraint: `Σ(processes × pool)` ≤ database/pooler connection limit; LLM calls are additionally capped by `LLM_MAX_CONCURRENCY` per worker, so total LLM concurrency = workers × that value and must respect the Groq account's RPM/TPM rate limits. In production, co-locate workers and Postgres in the same region/VPC (WAN round-trip latency dominates sequential per-call transactions otherwise).

## 5. Operations
- **Health:** `/health/live`, `/health/ready`; Compose healthchecks use them. Backend and frontend containers run as non-root (`voxguard` UID 10001 and `nginx` UID 101).
- **Monitoring:** dashboard "System" page and `/api/v1/system/status`; alert on oldest-queued age, `DEAD` jobs, `INVARIANT_BREACH` events, and LLM error rate.
- **Backups:** managed (Supabase) or `pg_dump` schedule; audit logs included.
- **Migrations:** forward-only in production; tested `upgrade -> downgrade -> upgrade` in development (`test_d03`). Never edit applied migrations.
- **Rollback:** redeploy previous image tag; schema changes are additive within a release.
- **Reproducibility:** `requirements.txt` is a full `pip freeze` of `requirements.in`; `frontend/package-lock.json` is pinned and committed; base images use fixed tags.

## 6. Production checklist (not satisfied by v1)
OIDC/SSO + RBAC instead of static keys; TLS termination and rate limiting at a reverse proxy; secret manager; retention/archival policy; partitioning; log shipping; DR drills.
