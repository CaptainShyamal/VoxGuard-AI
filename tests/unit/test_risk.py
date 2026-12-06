"""Unit tests U-09 and U-10 for ADR-06 risk scoring worked examples and random bounds."""

from __future__ import annotations

import random
import uuid
from decimal import Decimal

from voxguard.schemas.common import (
    AnalysisStatus,
    EvidenceType,
    PolicyCategory,
    ReviewStatus,
    RiskLevel,
    Severity,
    Verdict,
    ViolationSource,
)
from voxguard.services.policy_engine import CandidateViolation
from voxguard.services.risk import compute_risk


def _v(
    sev: Severity,
    cat: PolicyCategory,
    *,
    source: ViolationSource = ViolationSource.DETERMINISTIC,
    conf: str = "1.000",
) -> CandidateViolation:
    return CandidateViolation(
        policy_id=uuid.uuid4(),
        policy_key="TEST",
        policy_name="Test",
        source=source,
        category=cat,
        severity=sev,
        confidence=Decimal(conf),
        review_status=ReviewStatus.CONFIRMED if source == ViolationSource.DETERMINISTIC or Decimal(conf) >= Decimal("0.70") else ReviewStatus.NEEDS_REVIEW,
        description="test",
        evidence_type=EvidenceType.ABSENCE,
        evidence_detail={"checked_turns": [0]},
    )


def test_u09_adr06_worked_examples_a_through_g() -> None:
    # Case A: missing disclosure MEDIUM (0.30*0.7=0.21) + abusive HIGH (0.60*0.7=0.42) -> 54 HIGH
    res_a = compute_risk(
        [
            _v(Severity.MEDIUM, PolicyCategory.MISSING_MANDATORY_DISCLOSURE),
            _v(Severity.HIGH, PolicyCategory.ABUSIVE_COMMUNICATION),
        ],
        AnalysisStatus.COMPLETED,
    )
    assert res_a.risk_score == 54
    assert res_a.risk_level == RiskLevel.HIGH
    assert res_a.verdict == Verdict.NON_COMPLIANT

    # Case B: Guarantee CRITICAL -> 90 CRITICAL
    res_b = compute_risk(
        [_v(Severity.CRITICAL, PolicyCategory.UNAUTHORIZED_FINANCIAL_GUARANTEE)],
        AnalysisStatus.COMPLETED,
    )
    assert res_b.risk_score == 90
    assert res_b.risk_level == RiskLevel.CRITICAL

    # Case C: AI-only HIGH, c=0.85 -> raw 41, confirmed HIGH floor -> 50 HIGH
    res_c = compute_risk(
        [
            _v(
                Severity.HIGH,
                PolicyCategory.CONTEXT_DEPENDENT,
                source=ViolationSource.AI,
                conf="0.85",
            )
        ],
        AnalysisStatus.COMPLETED,
    )
    assert res_c.risk_score == 50
    assert res_c.risk_level == RiskLevel.HIGH
    assert res_c.verdict == Verdict.NON_COMPLIANT

    # Case D: AI-only HIGH, c=0.55 -> 26 MEDIUM, NEEDS_REVIEW, no floor
    res_d = compute_risk(
        [
            _v(
                Severity.HIGH,
                PolicyCategory.CONTEXT_DEPENDENT,
                source=ViolationSource.AI,
                conf="0.55",
            )
        ],
        AnalysisStatus.COMPLETED,
    )
    assert res_d.risk_score == 26
    assert res_d.risk_level == RiskLevel.MEDIUM
    assert res_d.verdict == Verdict.NEEDS_REVIEW

    # Case E: CRITICAL(1.0) + HIGH(0.9) + MEDIUM(0.7) -> 96 CRITICAL
    res_e = compute_risk(
        [
            _v(Severity.CRITICAL, PolicyCategory.SENSITIVE_INFO_DISCLOSURE),
            _v(Severity.HIGH, PolicyCategory.MISLEADING_FINANCIAL_CLAIM),
            _v(Severity.MEDIUM, PolicyCategory.MISSING_MANDATORY_DISCLOSURE),
        ],
        AnalysisStatus.COMPLETED,
    )
    assert res_e.risk_score == 96
    assert res_e.risk_level == RiskLevel.CRITICAL

    # Case F: No violations, COMPLETED -> 0 LOW COMPLIANT
    res_f = compute_risk([], AnalysisStatus.COMPLETED)
    assert res_f.risk_score == 0
    assert res_f.risk_level == RiskLevel.LOW
    assert res_f.verdict == Verdict.COMPLIANT

    # Case G: AI timeout, no deterministic violations, PARTIAL -> None, NEEDS_REVIEW
    res_g = compute_risk([], AnalysisStatus.PARTIAL)
    assert res_g.risk_score is None
    assert res_g.risk_level is None
    assert res_g.verdict == Verdict.NEEDS_REVIEW

    # PARTIAL with deterministic violation -> lower bound = True
    res_partial_det = compute_risk(
        [_v(Severity.MEDIUM, PolicyCategory.MISSING_MANDATORY_DISCLOSURE)],
        AnalysisStatus.PARTIAL,
    )
    assert res_partial_det.verdict == Verdict.NON_COMPLIANT
    assert res_partial_det.score_is_lower_bound is True

    # FAILED -> INCOMPLETE, None
    res_fail = compute_risk(
        [_v(Severity.CRITICAL, PolicyCategory.SENSITIVE_INFO_DISCLOSURE)],
        AnalysisStatus.FAILED,
    )
    assert res_fail.verdict == Verdict.INCOMPLETE
    assert res_fail.risk_score is None
    assert res_fail.risk_level is None


def test_u10_seeded_random_10000_bounds_and_monotonicity() -> None:
    rng = random.Random(2026)
    sevs = list(Severity)
    cats = list(PolicyCategory)

    # 100 simultaneous critical violations stay clamped <= 100
    many_critical = [_v(Severity.CRITICAL, PolicyCategory.SENSITIVE_INFO_DISCLOSURE) for _ in range(100)]
    res_100 = compute_risk(many_critical, AnalysisStatus.COMPLETED)
    assert res_100.risk_score == 100
    assert res_100.risk_level == RiskLevel.CRITICAL

    for _ in range(10_000):
        k = rng.randint(1, 8)
        base_set: list[CandidateViolation] = []
        for _j in range(k):
            src = rng.choice([ViolationSource.DETERMINISTIC, ViolationSource.AI])
            conf = "1.000" if src == ViolationSource.DETERMINISTIC else f"{rng.uniform(0.05, 1.0):.3f}"
            base_set.append(_v(rng.choice(sevs), rng.choice(cats), source=src, conf=conf))

        base_res = compute_risk(base_set, AnalysisStatus.COMPLETED)
        assert base_res.risk_score is not None
        assert 0 <= base_res.risk_score <= 100

        extra = _v(rng.choice(sevs), rng.choice(cats), source=ViolationSource.DETERMINISTIC)
        plus_res = compute_risk([*base_set, extra], AnalysisStatus.COMPLETED)
        assert plus_res.risk_score is not None
        assert 0 <= plus_res.risk_score <= 100
        assert plus_res.risk_score >= base_res.risk_score
