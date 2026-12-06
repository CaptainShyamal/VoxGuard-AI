"""Schemas for call ingestion, retrieval, analyses, violations, and reprocessing."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from voxguard.schemas.common import (
    AiCoverage,
    AiEvaluationStatus,
    AnalysisStatus,
    EvidenceType,
    PolicyCategory,
    ReviewStatus,
    RiskLevel,
    Severity,
    Verdict,
    ViolationSource,
)


class TurnInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=50_000)
    offset_seconds: int | None = Field(default=None, ge=0, le=86_400)


class CallSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_system: str = Field(min_length=1, max_length=64)
    external_call_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    customer_ref: str | None = Field(default=None, max_length=128)
    is_demo: bool = False
    started_at: datetime
    duration_seconds: int | None = Field(default=None, ge=0, le=86_400)
    turns: list[TurnInput] = Field(min_length=1, max_length=2000)
    metadata: dict[str, Any] = Field(default_factory=dict)


class CallSubmitResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: UUID
    analysis_id: UUID
    status: AnalysisStatus
    duplicate: bool


class BatchCallItemResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    status: int
    call_id: UUID | None = None
    analysis_id: UUID | None = None
    duplicate: bool | None = None
    error: dict[str, Any] | None = None


class BatchCallSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[dict[str, Any]] = Field(min_length=1, max_length=100)


class BatchCallSubmitResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    results: list[BatchCallItemResult]


class RedactedTurnOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idx: int
    speaker: str
    text: str
    offset_seconds: int | None = None


class PiiTokenSpanOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_type: str
    token: str
    turn_index: int
    start: int
    end: int


class PiiSummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_redactions: int = 0
    counts: dict[str, int] = Field(default_factory=dict)
    spans: list[PiiTokenSpanOut] = Field(default_factory=list)


class ViolationOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    analysis_id: UUID
    call_id: UUID
    policy_id: UUID
    policy_key: str
    policy_name: str
    source: ViolationSource
    category: PolicyCategory
    severity: Severity
    confidence: Decimal
    review_status: ReviewStatus
    description: str
    evidence_type: EvidenceType
    evidence_turn_index: int | None = None
    evidence_start: int | None = None
    evidence_end: int | None = None
    evidence_text: str | None = None
    evidence_detail: dict[str, Any] | None = None
    created_at: datetime


class ViolationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ViolationOut]
    next_cursor: str | None = None


class ScoreBreakdownItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    violation_id: UUID
    policy_key: str
    category: PolicyCategory
    severity: Severity
    severity_value: Decimal
    category_weight: Decimal
    confidence: Decimal
    p_i: Decimal


class InvariantResultItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invariant: str
    passed: bool
    detail: str


class AnalysisOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    call_id: UUID
    analysis_version: int
    trigger: str
    status: AnalysisStatus
    verdict: Verdict | None = None
    risk_score: int | None = None
    risk_level: RiskLevel | None = None
    score_is_lower_bound: bool
    ai_coverage: AiCoverage
    ai_evaluation_status: AiEvaluationStatus
    scoring_profile_id: UUID
    policy_snapshot: list[dict[str, Any]]
    policy_set_hash: str
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_prompt_version: str | None = None
    llm_latency_ms: int | None = None
    invariant_results: list[InvariantResultItem] | None = None
    llm_findings: dict[str, Any] | None = None
    error_code: str | None = None
    error_detail: str | None = None
    requested_by: str
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class CallSummaryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: UUID
    source_system: str
    external_call_id: str
    agent_id: str
    customer_ref: str | None = None
    is_demo: bool
    started_at: datetime
    duration_seconds: int | None = None
    turn_count: int
    status: AnalysisStatus | None = None
    verdict: Verdict | None = None
    risk_score: int | None = None
    risk_level: RiskLevel | None = None
    ai_coverage: AiCoverage | None = None
    ai_evaluation_status: AiEvaluationStatus | None = None
    violation_count: int = 0


class CallListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[CallSummaryItem]
    next_cursor: str | None = None


class CallDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: UUID
    source_system: str
    external_call_id: str
    agent_id: str
    customer_ref: str | None = None
    is_demo: bool
    started_at: datetime
    duration_seconds: int | None = None
    turn_count: int
    created_at: datetime
    transcript: list[RedactedTurnOut]
    pii_summary: PiiSummaryOut
    current_analysis: AnalysisOut | None = None
    violations: list[ViolationOut] = Field(default_factory=list)
    score_breakdown: list[ScoreBreakdownItem] = Field(default_factory=list)
    open_incident_id: UUID | None = None


class CallAnalysesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: UUID
    analyses: list[AnalysisOut]


class ReprocessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=500)


class ReprocessResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    call_id: UUID
    analysis_id: UUID
    analysis_version: int
    status: AnalysisStatus
