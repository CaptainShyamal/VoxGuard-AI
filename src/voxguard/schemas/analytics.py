"""Schemas for analytics, system status, invariant audit checks, and audit logs."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AnalyticsSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_calls: int
    processed_calls: int
    pending_calls: int
    partial_calls: int
    failed_calls: int
    compliant_calls: int
    non_compliant_calls: int
    needs_review_calls: int
    incomplete_calls: int
    needing_attention_calls: int
    total_violations: int
    open_incidents: int
    critical_incidents: int
    compliance_rate: float | None = None
    compliance_rate_denominator: str
    average_risk_score: float | None = None
    p95_risk_score: float | None = None
    latency_p50_ms: float | None = None
    latency_p95_ms: float | None = None
    degraded_ai_calls: int


class TimeseriesPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket: datetime
    value: float
    count: int


class TimeseriesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: str
    interval: str
    points: list[TimeseriesPoint]


class CategoryDistributionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str
    violation_count: int
    critical_count: int
    high_count: int


class RiskDistributionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    risk_level: str
    count: int


class AgentRiskSummaryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str
    total_calls: int
    non_compliant_calls: int
    non_compliance_rate: float
    average_risk_score: float | None = None


class SystemStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    api_status: str
    database_connected: bool
    database_source: str
    database_version: str | None = None
    llm_provider: str
    llm_model: str | None = None
    llm_status: str
    llm_fallback_enabled: bool
    llm_recent_error_rate: float | None = None
    queue_depth: int
    oldest_queued_age_seconds: float | None = None
    jobs_by_status: dict[str, int]
    analyses_by_status: dict[str, int]
    latency_p50_ms: float | None = None
    latency_p95_ms: float | None = None
    recent_errors: list[dict[str, Any]] = Field(default_factory=list)


class InvariantCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    violation_count: int
    passed: bool


class SystemInvariantsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    all_passed: bool
    checks: list[InvariantCheckResult]


class AuditLogOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    occurred_at: datetime
    event_type: str
    entity_type: str
    entity_id: UUID | None = None
    call_id: UUID | None = None
    actor: str
    request_id: str | None = None
    details: dict[str, Any]


class AuditLogListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[AuditLogOut]
    next_cursor: str | None = None
