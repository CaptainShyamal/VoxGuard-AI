"""Real database-backed analytics queries for dashboard and CSV export.

All metrics are computed strictly from persisted PostgreSQL rows.
Compliance rate denominator is explicitly defined as COMPLETED calls
(calls whose current analysis has status='COMPLETED'), so PARTIAL and FAILED
analyses never silently inflate compliance.
"""

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


def _build_call_filters(
    *,
    from_ts: datetime | None,
    to_ts: datetime | None,
    is_demo: bool | None,
    agent_id: str | None = None,
    category: str | None = None,
) -> tuple[str, dict[str, Any]]:
    clauses: list[str] = ["1=1"]
    params: dict[str, Any] = {}
    if from_ts is not None:
        clauses.append("c.started_at >= :from_ts")
        params["from_ts"] = from_ts
    if to_ts is not None:
        clauses.append("c.started_at <= :to_ts")
        params["to_ts"] = to_ts
    if is_demo is not None:
        clauses.append("c.is_demo = :is_demo")
        params["is_demo"] = is_demo
    if agent_id:
        clauses.append("c.agent_id = :agent_id")
        params["agent_id"] = agent_id
    if category:
        clauses.append(
            "EXISTS (SELECT 1 FROM violations vf WHERE vf.analysis_id = ca.id AND vf.category = :category)"
        )
        params["category"] = category
    return " AND ".join(clauses), params


def get_analytics_summary(
    session: Session,
    *,
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
    is_demo: bool | None = None,
) -> dict[str, Any]:
    where_sql, params = _build_call_filters(from_ts=from_ts, to_ts=to_ts, is_demo=is_demo)

    row = session.execute(
        text(
            f"""
            SELECT
                COUNT(*) AS total_calls,
                COUNT(*) FILTER (WHERE ca.status IN ('COMPLETED', 'PARTIAL', 'FAILED')) AS processed_calls,
                COUNT(*) FILTER (WHERE ca.status IN ('PENDING', 'RUNNING') OR ca.status IS NULL) AS pending_calls,
                COUNT(*) FILTER (WHERE ca.status = 'COMPLETED') AS completed_calls,
                COUNT(*) FILTER (WHERE ca.status = 'PARTIAL') AS partial_calls,
                COUNT(*) FILTER (WHERE ca.status = 'FAILED') AS failed_calls,
                COUNT(*) FILTER (WHERE ca.verdict = 'COMPLIANT') AS compliant_calls,
                COUNT(*) FILTER (WHERE ca.verdict = 'NON_COMPLIANT') AS non_compliant_calls,
                COUNT(*) FILTER (WHERE ca.verdict = 'NEEDS_REVIEW') AS needs_review_calls,
                COUNT(*) FILTER (WHERE ca.verdict = 'INCOMPLETE') AS incomplete_calls,
                COUNT(*) FILTER (
                    WHERE ca.status IN ('PARTIAL', 'FAILED')
                       OR ca.verdict = 'NEEDS_REVIEW'
                       OR ca.status IS NULL
                ) AS needing_attention_calls,
                COUNT(*) FILTER (
                    WHERE ca.ai_coverage IN ('TIMEOUT', 'UNAVAILABLE', 'INVALID_OUTPUT', 'EGRESS_BLOCKED')
                ) AS degraded_ai_calls,
                AVG(ca.risk_score)::float AS average_risk_score,
                percentile_cont(0.95) WITHIN GROUP (ORDER BY ca.risk_score)
                    FILTER (WHERE ca.risk_score IS NOT NULL) AS p95_risk_score,
                percentile_cont(0.50) WITHIN GROUP (
                    ORDER BY EXTRACT(EPOCH FROM (ca.finished_at - ca.created_at)) * 1000.0
                ) FILTER (WHERE ca.finished_at IS NOT NULL) AS latency_p50_ms,
                percentile_cont(0.95) WITHIN GROUP (
                    ORDER BY EXTRACT(EPOCH FROM (ca.finished_at - ca.created_at)) * 1000.0
                ) FILTER (WHERE ca.finished_at IS NOT NULL) AS latency_p95_ms
            FROM calls c
            LEFT JOIN call_analyses ca ON ca.id = c.current_analysis_id
            WHERE {where_sql}
            """
        ),
        params,
    ).mappings().one()

    viol_count = int(
        session.execute(
            text(
                f"""
                SELECT COUNT(*)
                FROM calls c
                JOIN call_analyses ca ON ca.id = c.current_analysis_id
                JOIN violations v ON v.analysis_id = ca.id
                WHERE {where_sql}
                """
            ),
            params,
        ).scalar_one()
    )

    inc_row = session.execute(
        text(
            f"""
            SELECT
                COUNT(*) FILTER (WHERE i.status IN ('OPEN', 'INVESTIGATING')) AS open_incidents,
                COUNT(*) FILTER (
                    WHERE i.status IN ('OPEN', 'INVESTIGATING') AND i.severity = 'CRITICAL'
                ) AS critical_incidents
            FROM incidents i
            JOIN calls c ON c.id = i.call_id
            LEFT JOIN call_analyses ca ON ca.id = c.current_analysis_id
            WHERE {where_sql}
            """
        ),
        params,
    ).mappings().one()

    completed_calls = int(row["completed_calls"] or 0)
    compliant_calls = int(row["compliant_calls"] or 0)
    compliance_rate = round(compliant_calls / completed_calls, 4) if completed_calls > 0 else None

    return {
        "total_calls": int(row["total_calls"] or 0),
        "processed_calls": int(row["processed_calls"] or 0),
        "pending_calls": int(row["pending_calls"] or 0),
        "partial_calls": int(row["partial_calls"] or 0),
        "failed_calls": int(row["failed_calls"] or 0),
        "compliant_calls": compliant_calls,
        "non_compliant_calls": int(row["non_compliant_calls"] or 0),
        "needs_review_calls": int(row["needs_review_calls"] or 0),
        "incomplete_calls": int(row["incomplete_calls"] or 0),
        "needing_attention_calls": int(row["needing_attention_calls"] or 0),
        "total_violations": viol_count,
        "open_incidents": int(inc_row["open_incidents"] or 0),
        "critical_incidents": int(inc_row["critical_incidents"] or 0),
        "compliance_rate": compliance_rate,
        "compliance_rate_denominator": "COMPLETED_CALLS",
        "average_risk_score": round(float(row["average_risk_score"]), 2)
        if row["average_risk_score"] is not None
        else None,
        "p95_risk_score": round(float(row["p95_risk_score"]), 2)
        if row["p95_risk_score"] is not None
        else None,
        "latency_p50_ms": round(float(row["latency_p50_ms"]), 2)
        if row["latency_p50_ms"] is not None
        else None,
        "latency_p95_ms": round(float(row["latency_p95_ms"]), 2)
        if row["latency_p95_ms"] is not None
        else None,
        "degraded_ai_calls": int(row["degraded_ai_calls"] or 0),
    }


def get_timeseries(
    session: Session,
    *,
    metric: str,
    interval: str,
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
    is_demo: bool | None = None,
    agent_id: str | None = None,
) -> list[dict[str, Any]]:
    trunc_unit = "hour" if interval == "hour" else "day"
    where_sql, params = _build_call_filters(
        from_ts=from_ts, to_ts=to_ts, is_demo=is_demo, agent_id=agent_id
    )

    if metric == "violations":
        sql = f"""
            SELECT
                date_trunc('{trunc_unit}', c.started_at) AS bucket,
                COUNT(v.id)::float AS value,
                COUNT(DISTINCT c.id) AS count
            FROM calls c
            LEFT JOIN call_analyses ca ON ca.id = c.current_analysis_id
            LEFT JOIN violations v ON v.analysis_id = ca.id
            WHERE {where_sql}
            GROUP BY 1
            ORDER BY 1 ASC
        """
    elif metric == "risk_avg":
        sql = f"""
            SELECT
                date_trunc('{trunc_unit}', c.started_at) AS bucket,
                COALESCE(AVG(ca.risk_score), 0)::float AS value,
                COUNT(c.id) AS count
            FROM calls c
            LEFT JOIN call_analyses ca ON ca.id = c.current_analysis_id
            WHERE {where_sql}
            GROUP BY 1
            ORDER BY 1 ASC
        """
    else:
        sql = f"""
            SELECT
                date_trunc('{trunc_unit}', c.started_at) AS bucket,
                COUNT(c.id)::float AS value,
                COUNT(c.id) AS count
            FROM calls c
            LEFT JOIN call_analyses ca ON ca.id = c.current_analysis_id
            WHERE {where_sql}
            GROUP BY 1
            ORDER BY 1 ASC
        """

    rows = session.execute(text(sql), params).mappings().all()
    return [
        {
            "bucket": r["bucket"],
            "value": round(float(r["value"]), 2),
            "count": int(r["count"]),
        }
        for r in rows
    ]


def get_category_distribution(
    session: Session,
    *,
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
    is_demo: bool | None = None,
    agent_id: str | None = None,
) -> list[dict[str, Any]]:
    where_sql, params = _build_call_filters(
        from_ts=from_ts, to_ts=to_ts, is_demo=is_demo, agent_id=agent_id
    )
    rows = session.execute(
        text(
            f"""
            SELECT
                v.category AS category,
                COUNT(*) AS violation_count,
                COUNT(*) FILTER (WHERE v.severity = 'CRITICAL') AS critical_count,
                COUNT(*) FILTER (WHERE v.severity = 'HIGH') AS high_count
            FROM calls c
            JOIN call_analyses ca ON ca.id = c.current_analysis_id
            JOIN violations v ON v.analysis_id = ca.id
            WHERE {where_sql}
            GROUP BY v.category
            ORDER BY violation_count DESC, v.category ASC
            """
        ),
        params,
    ).mappings().all()
    return [
        {
            "category": r["category"],
            "violation_count": int(r["violation_count"]),
            "critical_count": int(r["critical_count"]),
            "high_count": int(r["high_count"]),
        }
        for r in rows
    ]


def get_risk_distribution(
    session: Session,
    *,
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
    is_demo: bool | None = None,
    agent_id: str | None = None,
) -> list[dict[str, Any]]:
    where_sql, params = _build_call_filters(
        from_ts=from_ts, to_ts=to_ts, is_demo=is_demo, agent_id=agent_id
    )
    rows = session.execute(
        text(
            f"""
            SELECT
                COALESCE(ca.risk_level::text, 'UNSCORED') AS risk_level,
                COUNT(*) AS count
            FROM calls c
            LEFT JOIN call_analyses ca ON ca.id = c.current_analysis_id
            WHERE {where_sql}
            GROUP BY 1
            """
        ),
        params,
    ).mappings().all()
    order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "UNSCORED": 4}
    items = [{"risk_level": r["risk_level"], "count": int(r["count"])} for r in rows]
    items.sort(key=lambda x: order.get(str(x["risk_level"]), 99))
    return items


def get_agent_summaries(
    session: Session,
    *,
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
    is_demo: bool | None = None,
    min_calls: int = 1,
    limit: int = 20,
) -> list[dict[str, Any]]:
    where_sql, params = _build_call_filters(from_ts=from_ts, to_ts=to_ts, is_demo=is_demo)
    params["min_calls"] = max(1, min_calls)
    params["limit"] = max(1, min(100, limit))
    rows = session.execute(
        text(
            f"""
            SELECT
                c.agent_id AS agent_id,
                COUNT(*) AS total_calls,
                COUNT(*) FILTER (WHERE ca.verdict = 'NON_COMPLIANT') AS non_compliant_calls,
                (COUNT(*) FILTER (WHERE ca.verdict = 'NON_COMPLIANT'))::float / COUNT(*) AS non_compliance_rate,
                AVG(ca.risk_score)::float AS average_risk_score
            FROM calls c
            LEFT JOIN call_analyses ca ON ca.id = c.current_analysis_id
            WHERE {where_sql}
            GROUP BY c.agent_id
            HAVING COUNT(*) >= :min_calls
            ORDER BY non_compliance_rate DESC, non_compliant_calls DESC, c.agent_id ASC
            LIMIT :limit
            """
        ),
        params,
    ).mappings().all()
    return [
        {
            "agent_id": r["agent_id"],
            "total_calls": int(r["total_calls"]),
            "non_compliant_calls": int(r["non_compliant_calls"]),
            "non_compliance_rate": round(float(r["non_compliance_rate"]), 4),
            "average_risk_score": round(float(r["average_risk_score"]), 2)
            if r["average_risk_score"] is not None
            else None,
        }
        for r in rows
    ]


def _csv_safe(value: object) -> str:
    text_val = "" if value is None else str(value)
    if text_val and text_val[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text_val
    return text_val


def export_calls_csv(
    session: Session,
    *,
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
    is_demo: bool | None = None,
    agent_id: str | None = None,
    category: str | None = None,
) -> str:
    where_sql, params = _build_call_filters(
        from_ts=from_ts, to_ts=to_ts, is_demo=is_demo, agent_id=agent_id, category=category
    )
    rows = session.execute(
        text(
            f"""
            SELECT
                c.id AS call_id,
                c.source_system,
                c.external_call_id,
                c.agent_id,
                c.is_demo,
                c.started_at,
                c.turn_count,
                ca.status,
                ca.verdict,
                ca.risk_score,
                ca.risk_level,
                ca.ai_coverage,
                (SELECT COUNT(*) FROM violations v WHERE v.analysis_id = ca.id) AS violation_count
            FROM calls c
            LEFT JOIN call_analyses ca ON ca.id = c.current_analysis_id
            WHERE {where_sql}
            ORDER BY c.started_at DESC, c.id DESC
            LIMIT 10000
            """
        ),
        params,
    ).mappings().all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "call_id",
            "source_system",
            "external_call_id",
            "agent_id",
            "is_demo",
            "started_at",
            "turn_count",
            "status",
            "verdict",
            "risk_score",
            "risk_level",
            "ai_coverage",
            "violation_count",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                _csv_safe(r["call_id"]),
                _csv_safe(r["source_system"]),
                _csv_safe(r["external_call_id"]),
                _csv_safe(r["agent_id"]),
                r["is_demo"],
                r["started_at"].isoformat() if r["started_at"] else "",
                r["turn_count"],
                _csv_safe(r["status"]),
                _csv_safe(r["verdict"]),
                "" if r["risk_score"] is None else r["risk_score"],
                _csv_safe(r["risk_level"]),
                _csv_safe(r["ai_coverage"]),
                r["violation_count"],
            ]
        )
    return buf.getvalue()
