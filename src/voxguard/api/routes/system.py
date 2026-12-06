"""System status, live SQL invariant checks, and audit-log browser routes."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from voxguard.api.deps import require_dashboard_key
from voxguard.config import Settings, get_settings
from voxguard.db.session import get_db
from voxguard.schemas.analytics import (
    AuditLogListResponse,
    AuditLogOut,
    InvariantCheckResult,
    SystemInvariantsResponse,
    SystemStatusResponse,
)
from voxguard.services.invariants import run_db_invariant_audit
from voxguard.worker import build_llm_provider

router = APIRouter(tags=["system"])


def _classify_db_source(database_url: str) -> str:
    host = (urlsplit(database_url).hostname or "").lower()
    if "supabase" in host:
        return "supabase"
    if host in {"localhost", "127.0.0.1", "db", "::1"}:
        return "local"
    return "external"


@router.get("/system/status", response_model=SystemStatusResponse)
async def system_status(
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SystemStatusResponse:
    db_connected = False
    db_version: str | None = None
    try:
        db_version = str(session.execute(text("SELECT version()")).scalar_one())
        db_connected = True
    except Exception:
        db_connected = False

    jobs_by_status: dict[str, int] = {}
    analyses_by_status: dict[str, int] = {}
    queue_depth = 0
    oldest_age: float | None = None
    latency_p50: float | None = None
    latency_p95: float | None = None
    llm_error_rate: float | None = None
    recent_errors: list[dict[str, Any]] = []

    if db_connected:
        for r in session.execute(
            text("SELECT status::text, COUNT(*) FROM processing_jobs GROUP BY status")
        ).all():
            jobs_by_status[str(r[0])] = int(r[1])
        queue_depth = jobs_by_status.get("QUEUED", 0) + jobs_by_status.get("LEASED", 0)

        age_val = session.execute(
            text(
                "SELECT EXTRACT(EPOCH FROM (now() - MIN(created_at))) "
                "FROM processing_jobs WHERE status = 'QUEUED'"
            )
        ).scalar_one()
        oldest_age = round(float(age_val), 2) if age_val is not None else None

        for r in session.execute(
            text("SELECT status::text, COUNT(*) FROM call_analyses GROUP BY status")
        ).all():
            analyses_by_status[str(r[0])] = int(r[1])

        lat_row = session.execute(
            text(
                """
                SELECT
                    percentile_cont(0.50) WITHIN GROUP (
                        ORDER BY EXTRACT(EPOCH FROM (finished_at - created_at)) * 1000.0
                    ) FILTER (WHERE finished_at IS NOT NULL) AS p50,
                    percentile_cont(0.95) WITHIN GROUP (
                        ORDER BY EXTRACT(EPOCH FROM (finished_at - created_at)) * 1000.0
                    ) FILTER (WHERE finished_at IS NOT NULL) AS p95
                FROM call_analyses
                """
            )
        ).mappings().one()
        latency_p50 = round(float(lat_row["p50"]), 2) if lat_row["p50"] is not None else None
        latency_p95 = round(float(lat_row["p95"]), 2) if lat_row["p95"] is not None else None

        llm_stats = session.execute(
            text(
                """
                SELECT
                    COUNT(*) FILTER (WHERE ai_coverage <> 'NOT_REQUIRED') AS total_ai,
                    COUNT(*) FILTER (
                        WHERE ai_coverage IN ('TIMEOUT', 'UNAVAILABLE', 'INVALID_OUTPUT', 'EGRESS_BLOCKED')
                    ) AS failed_ai
                FROM call_analyses
                WHERE status IN ('COMPLETED', 'PARTIAL', 'FAILED')
                """
            )
        ).mappings().one()
        total_ai = int(llm_stats["total_ai"] or 0)
        failed_ai = int(llm_stats["failed_ai"] or 0)
        if total_ai > 0:
            llm_error_rate = round(failed_ai / total_ai, 4)

        err_rows = session.execute(
            text(
                """
                SELECT id, call_id, analysis_version, status::text, error_code, error_detail, ai_coverage::text, created_at
                FROM call_analyses
                WHERE status = 'FAILED'
                   OR ai_coverage IN ('TIMEOUT', 'UNAVAILABLE', 'INVALID_OUTPUT', 'EGRESS_BLOCKED')
                ORDER BY created_at DESC
                LIMIT 20
                """
            )
        ).mappings().all()
        recent_errors = [
            {
                "analysis_id": str(er["id"]),
                "call_id": str(er["call_id"]),
                "analysis_version": er["analysis_version"],
                "status": er["status"],
                "ai_coverage": er["ai_coverage"],
                "error_code": er["error_code"],
                "error_detail": er["error_detail"],
                "created_at": er["created_at"].isoformat(),
            }
            for er in err_rows
        ]

    provider = build_llm_provider(settings)
    if not provider.is_configured:
        llm_status = "disabled" if settings.LLM_PROVIDER == "disabled" else "unconfigured"
        llm_model = settings.GROQ_MODEL or None
    else:
        probe_status, _probe_detail = await provider.health_check()
        llm_status = probe_status
        llm_model = provider.model_name

    return SystemStatusResponse(
        api_status="ok",
        database_connected=db_connected,
        database_source=_classify_db_source(settings.DATABASE_URL),
        database_version=db_version,
        llm_provider=provider.provider_name,
        llm_model=llm_model,
        llm_status=llm_status,
        llm_fallback_enabled=settings.LLM_FALLBACK_ENABLED,
        llm_recent_error_rate=llm_error_rate,
        queue_depth=queue_depth,
        oldest_queued_age_seconds=oldest_age,
        jobs_by_status=jobs_by_status,
        analyses_by_status=analyses_by_status,
        latency_p50_ms=latency_p50,
        latency_p95_ms=latency_p95,
        recent_errors=recent_errors,
    )


@router.get("/system/invariants", response_model=SystemInvariantsResponse)
def system_invariants(
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> SystemInvariantsResponse:
    raw_checks = run_db_invariant_audit(session)
    checks = [InvariantCheckResult(**c) for c in raw_checks]
    return SystemInvariantsResponse(
        all_passed=all(c.passed for c in checks),
        checks=checks,
    )


@router.get("/audit-logs", response_model=AuditLogListResponse)
def list_audit_logs(
    call_id: UUID | None = None,
    event_type: str | None = None,
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: int | None = Query(default=None, ge=1),
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> AuditLogListResponse:
    clauses = ["1=1"]
    params: dict[str, Any] = {"limit": limit + 1}

    if call_id is not None:
        clauses.append("call_id = :call_id")
        params["call_id"] = call_id
    if event_type:
        clauses.append("event_type = :event_type")
        params["event_type"] = event_type
    if from_ts is not None:
        clauses.append("occurred_at >= :from_ts")
        params["from_ts"] = from_ts
    if to_ts is not None:
        clauses.append("occurred_at <= :to_ts")
        params["to_ts"] = to_ts
    if cursor is not None:
        clauses.append("id < :cursor")
        params["cursor"] = cursor

    where_sql = " AND ".join(clauses)
    rows = session.execute(
        text(
            f"""
            SELECT id, occurred_at, event_type, entity_type, entity_id, call_id, actor, request_id, details
            FROM audit_logs
            WHERE {where_sql}
            ORDER BY id DESC
            LIMIT :limit
            """
        ),
        params,
    ).mappings().all()

    has_more = len(rows) > limit
    page_rows = rows[:limit]
    items = [
        AuditLogOut(
            id=int(r["id"]),
            occurred_at=r["occurred_at"],
            event_type=r["event_type"],
            entity_type=r["entity_type"],
            entity_id=UUID(str(r["entity_id"])) if r["entity_id"] else None,
            call_id=UUID(str(r["call_id"])) if r["call_id"] else None,
            actor=r["actor"],
            request_id=r["request_id"],
            details=r["details"] or {},
        )
        for r in page_rows
    ]
    next_cursor = str(items[-1].id) if has_more and items else None
    return AuditLogListResponse(items=items, next_cursor=next_cursor)
