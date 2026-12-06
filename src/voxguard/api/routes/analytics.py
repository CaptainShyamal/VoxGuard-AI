"""Analytics endpoints backed by real SQL aggregations."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from voxguard.api.deps import require_dashboard_key
from voxguard.db.session import get_db
from voxguard.schemas.analytics import (
    AgentRiskSummaryItem,
    AnalyticsSummaryResponse,
    CategoryDistributionItem,
    RiskDistributionItem,
    TimeseriesPoint,
    TimeseriesResponse,
)
from voxguard.services.analytics import (
    export_calls_csv,
    get_agent_summaries,
    get_analytics_summary,
    get_category_distribution,
    get_risk_distribution,
    get_timeseries,
)

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/summary", response_model=AnalyticsSummaryResponse)
def analytics_summary(
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    is_demo: bool | None = None,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> AnalyticsSummaryResponse:
    data = get_analytics_summary(session, from_ts=from_ts, to_ts=to_ts, is_demo=is_demo)
    return AnalyticsSummaryResponse(**data)


@router.get("/timeseries", response_model=TimeseriesResponse)
def analytics_timeseries(
    metric: str = Query(default="calls", pattern="^(calls|violations|risk_avg)$"),
    interval: str = Query(default="day", pattern="^(hour|day)$"),
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    is_demo: bool | None = None,
    agent_id: str | None = None,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> TimeseriesResponse:
    points = get_timeseries(
        session,
        metric=metric,
        interval=interval,
        from_ts=from_ts,
        to_ts=to_ts,
        is_demo=is_demo,
        agent_id=agent_id,
    )
    return TimeseriesResponse(
        metric=metric,
        interval=interval,
        points=[TimeseriesPoint(**p) for p in points],
    )


@router.get("/by-category", response_model=list[CategoryDistributionItem])
def analytics_by_category(
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    is_demo: bool | None = None,
    agent_id: str | None = None,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> list[CategoryDistributionItem]:
    rows = get_category_distribution(
        session, from_ts=from_ts, to_ts=to_ts, is_demo=is_demo, agent_id=agent_id
    )
    return [CategoryDistributionItem(**r) for r in rows]


@router.get("/risk-distribution", response_model=list[RiskDistributionItem])
def analytics_risk_distribution(
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    is_demo: bool | None = None,
    agent_id: str | None = None,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> list[RiskDistributionItem]:
    rows = get_risk_distribution(
        session, from_ts=from_ts, to_ts=to_ts, is_demo=is_demo, agent_id=agent_id
    )
    return [RiskDistributionItem(**r) for r in rows]


@router.get("/agents", response_model=list[AgentRiskSummaryItem])
def analytics_agents(
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    is_demo: bool | None = None,
    min_calls: int = Query(default=1, ge=1, le=1000),
    limit: int = Query(default=20, ge=1, le=100),
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> list[AgentRiskSummaryItem]:
    rows = get_agent_summaries(
        session, from_ts=from_ts, to_ts=to_ts, is_demo=is_demo, min_calls=min_calls, limit=limit
    )
    return [AgentRiskSummaryItem(**r) for r in rows]


@router.get("/export")
def analytics_export(
    format: str = Query(default="csv", pattern="^csv$"),
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    is_demo: bool | None = None,
    agent_id: str | None = None,
    category: str | None = None,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> Response:
    csv_body = export_calls_csv(
        session,
        from_ts=from_ts,
        to_ts=to_ts,
        is_demo=is_demo,
        agent_id=agent_id,
        category=category,
    )
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="voxguard-calls.csv"'},
    )
