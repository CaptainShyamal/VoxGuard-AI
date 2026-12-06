"""Authoritative bounded risk scoring and verdict computation (ADR-06).

Verdict and score are computed solely in deterministic Python code here, never by
an LLM. Uses Decimal arithmetic with ROUND_HALF_UP and strict clamping to [0, 100].
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from voxguard.schemas.common import (
    AnalysisStatus,
    PolicyCategory,
    RiskLevel,
    Severity,
    Verdict,
    ViolationSource,
)
from voxguard.services.policy_engine import CandidateViolation

DEFAULT_SEVERITY_VALUES: dict[str, Decimal] = {
    "LOW": Decimal("0.10"),
    "MEDIUM": Decimal("0.30"),
    "HIGH": Decimal("0.60"),
    "CRITICAL": Decimal("0.90"),
}

DEFAULT_CATEGORY_WEIGHTS: dict[str, Decimal] = {
    PolicyCategory.SENSITIVE_INFO_DISCLOSURE.value: Decimal("1.0"),
    PolicyCategory.UNAUTHORIZED_FINANCIAL_GUARANTEE.value: Decimal("1.0"),
    PolicyCategory.MISLEADING_FINANCIAL_CLAIM.value: Decimal("0.9"),
    PolicyCategory.FAILURE_TO_ESCALATE.value: Decimal("0.9"),
    PolicyCategory.UNAUTHORIZED_COMMITMENT.value: Decimal("0.8"),
    PolicyCategory.CONTEXT_DEPENDENT.value: Decimal("0.8"),
    PolicyCategory.MISSING_MANDATORY_DISCLOSURE.value: Decimal("0.7"),
    PolicyCategory.ABUSIVE_COMMUNICATION.value: Decimal("0.7"),
}

DEFAULT_THRESHOLDS: dict[str, int] = {
    "MEDIUM": 25,
    "HIGH": 50,
    "CRITICAL": 75,
}

DEFAULT_SCORE_FLOORS: dict[str, int] = {
    "HIGH": 50,
    "CRITICAL": 75,
}


@dataclass(frozen=True)
class ScoringProfileConfig:
    severity_values: Mapping[str, Decimal] = field(default_factory=lambda: dict(DEFAULT_SEVERITY_VALUES))
    category_weights: Mapping[str, Decimal] = field(default_factory=lambda: dict(DEFAULT_CATEGORY_WEIGHTS))
    thresholds: Mapping[str, int] = field(default_factory=lambda: dict(DEFAULT_THRESHOLDS))
    score_floors: Mapping[str, int] = field(default_factory=lambda: dict(DEFAULT_SCORE_FLOORS))
    ai_confidence_threshold: Decimal = Decimal("0.70")

    @classmethod
    def from_raw(
        cls,
        *,
        severity_values: Mapping[str, float | int | str | Decimal],
        category_weights: Mapping[str, float | int | str | Decimal],
        thresholds: Mapping[str, int],
        score_floors: Mapping[str, int],
        ai_confidence_threshold: float | str | Decimal,
    ) -> ScoringProfileConfig:
        return cls(
            severity_values={k: Decimal(str(v)) for k, v in severity_values.items()},
            category_weights={k: Decimal(str(v)) for k, v in category_weights.items()},
            thresholds={k: int(v) for k, v in thresholds.items()},
            score_floors={k: int(v) for k, v in score_floors.items()},
            ai_confidence_threshold=Decimal(str(ai_confidence_threshold)),
        )


@dataclass(frozen=True)
class ViolationRiskContribution:
    policy_key: str
    category: PolicyCategory
    severity: Severity
    severity_value: Decimal
    category_weight: Decimal
    confidence: Decimal
    p_i: Decimal


@dataclass(frozen=True)
class RiskAssessment:
    verdict: Verdict
    risk_score: int | None
    risk_level: RiskLevel | None
    score_is_lower_bound: bool
    contributions: tuple[ViolationRiskContribution, ...] = ()


def is_confirmed_violation(violation: CandidateViolation, profile: ScoringProfileConfig) -> bool:
    """Return True if a violation is deterministic or high-confidence AI."""
    if violation.source == ViolationSource.DETERMINISTIC:
        return True
    return violation.confidence >= profile.ai_confidence_threshold


def _clamp_decimal(value: Decimal, low: Decimal, high: Decimal) -> Decimal:
    return max(low, min(high, value))


def _level_for_score(score: int, thresholds: Mapping[str, int]) -> RiskLevel:
    if score >= int(thresholds.get("CRITICAL", 75)):
        return RiskLevel.CRITICAL
    if score >= int(thresholds.get("HIGH", 50)):
        return RiskLevel.HIGH
    if score >= int(thresholds.get("MEDIUM", 25)):
        return RiskLevel.MEDIUM
    return RiskLevel.LOW


def compute_risk(
    violations: Sequence[CandidateViolation],
    status: AnalysisStatus,
    profile: ScoringProfileConfig | None = None,
) -> RiskAssessment:
    """Compute bounded risk score, level, and verdict per ADR-06 rules."""
    cfg = profile or ScoringProfileConfig()

    # Rule 1: FAILED analysis always yields INCOMPLETE with NULL score.
    if status == AnalysisStatus.FAILED:
        return RiskAssessment(
            verdict=Verdict.INCOMPLETE,
            risk_score=None,
            risk_level=None,
            score_is_lower_bound=False,
            contributions=(),
        )

    if status not in (AnalysisStatus.COMPLETED, AnalysisStatus.PARTIAL):
        raise ValueError(f"compute_risk requires terminal status, got {status}")

    # Rule 4 & 5 when no violations exist.
    if not violations:
        if status == AnalysisStatus.PARTIAL:
            return RiskAssessment(
                verdict=Verdict.NEEDS_REVIEW,
                risk_score=None,
                risk_level=None,
                score_is_lower_bound=False,
                contributions=(),
            )
        return RiskAssessment(
            verdict=Verdict.COMPLIANT,
            risk_score=0,
            risk_level=RiskLevel.LOW,
            score_is_lower_bound=False,
            contributions=(),
        )

    contributions: list[ViolationRiskContribution] = []
    survival_product = Decimal("1")
    confirmed_severities: list[Severity] = []

    for v in violations:
        sev_key = v.severity.value
        cat_key = v.category.value
        s_i = _clamp_decimal(cfg.severity_values[sev_key], Decimal("0"), Decimal("1"))
        w_i = _clamp_decimal(cfg.category_weights[cat_key], Decimal("0"), Decimal("1"))
        c_i = (
            Decimal("1")
            if v.source == ViolationSource.DETERMINISTIC
            else _clamp_decimal(v.confidence, Decimal("0"), Decimal("1"))
        )
        p_i = _clamp_decimal(s_i * w_i * c_i, Decimal("0"), Decimal("0.999999"))
        survival_product *= Decimal("1") - p_i
        contributions.append(
            ViolationRiskContribution(
                policy_key=v.policy_key,
                category=v.category,
                severity=v.severity,
                severity_value=s_i,
                category_weight=w_i,
                confidence=c_i,
                p_i=p_i,
            )
        )
        if is_confirmed_violation(v, cfg):
            confirmed_severities.append(v.severity)

    raw = Decimal("1") - survival_product
    rounded = int((Decimal("100") * raw).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    score = max(0, min(100, rounded))

    if confirmed_severities:
        # Rule 2: Any confirmed violation -> NON_COMPLIANT, apply floors.
        if Severity.CRITICAL in confirmed_severities:
            score = max(score, int(cfg.score_floors.get("CRITICAL", 75)))
        if Severity.HIGH in confirmed_severities:
            score = max(score, int(cfg.score_floors.get("HIGH", 50)))
        score = max(0, min(100, score))
        level = _level_for_score(score, cfg.thresholds)
        return RiskAssessment(
            verdict=Verdict.NON_COMPLIANT,
            risk_score=score,
            risk_level=level,
            score_is_lower_bound=(status == AnalysisStatus.PARTIAL),
            contributions=tuple(contributions),
        )

    # Rule 3: Violations exist but all are low-confidence AI -> NEEDS_REVIEW without floors.
    level = _level_for_score(score, cfg.thresholds)
    return RiskAssessment(
        verdict=Verdict.NEEDS_REVIEW,
        risk_score=score,
        risk_level=level,
        score_is_lower_bound=False,
        contributions=tuple(contributions),
    )
