"""Shared domain enumerations and RFC-7807-style error models."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AnalysisStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


class Verdict(StrEnum):
    COMPLIANT = "COMPLIANT"
    NON_COMPLIANT = "NON_COMPLIANT"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    INCOMPLETE = "INCOMPLETE"


class RiskLevel(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class Severity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


SEVERITY_ORDER: dict[Severity, int] = {
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}


class RuleType(StrEnum):
    PATTERN_FORBIDDEN = "PATTERN_FORBIDDEN"
    DISCLOSURE_REQUIRED = "DISCLOSURE_REQUIRED"
    ESCALATION_REQUIRED = "ESCALATION_REQUIRED"
    PII_DISCLOSURE = "PII_DISCLOSURE"
    AI_CONTEXTUAL = "AI_CONTEXTUAL"


class AiCoverage(StrEnum):
    NOT_REQUIRED = "NOT_REQUIRED"
    FULL = "FULL"
    TIMEOUT = "TIMEOUT"
    UNAVAILABLE = "UNAVAILABLE"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    EGRESS_BLOCKED = "EGRESS_BLOCKED"


class AiEvaluationStatus(StrEnum):
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    UNAVAILABLE = "UNAVAILABLE"
    SKIPPED = "SKIPPED"


def derive_ai_evaluation_status(ai_coverage: AiCoverage | str) -> AiEvaluationStatus:
    """Map internal ai_coverage state to the public API ai_evaluation_status."""
    cov = AiCoverage(ai_coverage)
    if cov == AiCoverage.FULL:
        return AiEvaluationStatus.COMPLETED
    if cov == AiCoverage.NOT_REQUIRED:
        return AiEvaluationStatus.SKIPPED
    if cov == AiCoverage.UNAVAILABLE:
        return AiEvaluationStatus.UNAVAILABLE
    return AiEvaluationStatus.FAILED


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    LEASED = "LEASED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    DEAD = "DEAD"


class IncidentStatus(StrEnum):
    OPEN = "OPEN"
    INVESTIGATING = "INVESTIGATING"
    RESOLVED = "RESOLVED"
    FALSE_POSITIVE = "FALSE_POSITIVE"


class ViolationSource(StrEnum):
    DETERMINISTIC = "DETERMINISTIC"
    AI = "AI"


class ReviewStatus(StrEnum):
    CONFIRMED = "CONFIRMED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class EvidenceType(StrEnum):
    SPAN = "SPAN"
    ABSENCE = "ABSENCE"


class PolicyCategory(StrEnum):
    SENSITIVE_INFO_DISCLOSURE = "SENSITIVE_INFO_DISCLOSURE"
    UNAUTHORIZED_FINANCIAL_GUARANTEE = "UNAUTHORIZED_FINANCIAL_GUARANTEE"
    MISLEADING_FINANCIAL_CLAIM = "MISLEADING_FINANCIAL_CLAIM"
    FAILURE_TO_ESCALATE = "FAILURE_TO_ESCALATE"
    UNAUTHORIZED_COMMITMENT = "UNAUTHORIZED_COMMITMENT"
    CONTEXT_DEPENDENT = "CONTEXT_DEPENDENT"
    MISSING_MANDATORY_DISCLOSURE = "MISSING_MANDATORY_DISCLOSURE"
    ABUSIVE_COMMUNICATION = "ABUSIVE_COMMUNICATION"


class ErrorDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str | None = None
    reason: str


class ErrorBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    details: list[dict[str, Any]] = Field(default_factory=list)
    request_id: str


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: ErrorBody
