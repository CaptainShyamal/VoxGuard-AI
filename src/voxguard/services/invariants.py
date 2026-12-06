"""Invariant verifier (pre-commit assertions + DB SQL audit queries).

Enforces Invariants I1-I10 in application code before finalisation commits and
provides live SQL audit queries for GET /system/invariants.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from voxguard.schemas.calls import InvariantResultItem
from voxguard.schemas.common import (
    AiCoverage,
    AnalysisStatus,
    EvidenceType,
    RiskLevel,
    Severity,
    Verdict,
    ViolationSource,
)
from voxguard.services.pii import RedactedTranscript, scan_for_unredacted_pii
from voxguard.services.policy_engine import CandidateViolation
from voxguard.services.risk import RiskAssessment, ScoringProfileConfig


class InvariantViolationError(RuntimeError):
    """Raised when a pre-commit invariant assertion fails (aborts transaction)."""

    def __init__(self, invariant: str, detail: str, results: list[InvariantResultItem]) -> None:
        super().__init__(f"{invariant}: {detail}")
        self.invariant = invariant
        self.detail = detail
        self.results = results


@dataclass(frozen=True)
class FinalisationCheckInput:
    transcript: RedactedTranscript
    status: AnalysisStatus
    ai_coverage: AiCoverage
    assessment: RiskAssessment
    violations: Sequence[CandidateViolation]
    finished_at: datetime | None
    audit_event_types: Sequence[str]
    profile: ScoringProfileConfig
    egress_pii_clean: bool = True
    prior_good_analysis_exists: bool = False
    updating_current_analysis_pointer: bool = True


def verify_analysis_invariants(payload: FinalisationCheckInput) -> list[InvariantResultItem]:
    """Verify I2-I9 invariants on a finalisation payload before DB commit.

    Raises InvariantViolationError if any invariant fails.
    """
    results: list[InvariantResultItem] = []

    # I2: Critical deterministic violation never silently becomes compliant.
    has_critical_det = any(
        v.source == ViolationSource.DETERMINISTIC and (v.is_critical or v.severity == Severity.CRITICAL)
        for v in payload.violations
    )
    if has_critical_det and payload.status != AnalysisStatus.FAILED:
        i2_ok = (
            payload.assessment.verdict == Verdict.NON_COMPLIANT
            and payload.assessment.risk_level == RiskLevel.CRITICAL
            and payload.assessment.risk_score is not None
            and payload.assessment.risk_score >= int(payload.profile.score_floors.get("CRITICAL", 75))
        )
        detail = (
            "Critical deterministic violation enforced as NON_COMPLIANT/CRITICAL"
            if i2_ok
            else f"Breach: verdict={payload.assessment.verdict}, level={payload.assessment.risk_level}, score={payload.assessment.risk_score}"
        )
    else:
        i2_ok = True
        detail = "No unaddressed critical deterministic violation override"
    results.append(InvariantResultItem(invariant="I2_CRITICAL_DETERMINISTIC_AUTHORITY", passed=i2_ok, detail=detail))

    # I3: Every recorded violation has traceable evidence.
    turns_by_idx = {t.idx: t for t in payload.transcript.turns}
    i3_ok = True
    i3_detail = f"Verified evidence on {len(payload.violations)} violation(s)"
    for v in payload.violations:
        if v.evidence_type == EvidenceType.SPAN:
            turn = turns_by_idx.get(v.evidence_turn_index if v.evidence_turn_index is not None else -1)
            if (
                turn is None
                or v.evidence_start is None
                or v.evidence_end is None
                or v.evidence_start < 0
                or v.evidence_end <= v.evidence_start
                or v.evidence_end > len(turn.text)
                or not v.evidence_text
                or turn.text[v.evidence_start : v.evidence_end] != v.evidence_text
            ):
                i3_ok = False
                i3_detail = f"Invalid SPAN evidence on policy {v.policy_key}"
                break
        elif v.evidence_type == EvidenceType.ABSENCE:
            if not v.evidence_detail or "checked_turns" not in v.evidence_detail or not isinstance(v.evidence_detail["checked_turns"], list):
                i3_ok = False
                i3_detail = f"Invalid ABSENCE evidence on policy {v.policy_key}"
                break
        else:
            i3_ok = False
            i3_detail = f"Unknown evidence_type {v.evidence_type}"
            break
    results.append(InvariantResultItem(invariant="I3_VIOLATION_EVIDENCE_TRACEABLE", passed=i3_ok, detail=i3_detail))

    # I4: Risk scores stay within [0, 100] and match level/nullability.
    score = payload.assessment.risk_score
    level = payload.assessment.risk_level
    i4_ok = (score is None) == (level is None)
    if score is not None:
        i4_ok = i4_ok and (0 <= score <= 100)
        if i4_ok:
            thresholds = payload.profile.thresholds
            expected_level = (
                RiskLevel.CRITICAL
                if score >= int(thresholds.get("CRITICAL", 75))
                else RiskLevel.HIGH
                if score >= int(thresholds.get("HIGH", 50))
                else RiskLevel.MEDIUM
                if score >= int(thresholds.get("MEDIUM", 25))
                else RiskLevel.LOW
            )
            i4_ok = level == expected_level
    i4_detail = f"score={score}, level={level}" if i4_ok else f"Invalid score/level pair: score={score}, level={level}"
    results.append(InvariantResultItem(invariant="I4_RISK_SCORE_BOUNDS", passed=i4_ok, detail=i4_detail))

    # I5: Invalid/missing AI output never accepted as compliant.
    degraded_ai = payload.ai_coverage in (
        AiCoverage.TIMEOUT,
        AiCoverage.UNAVAILABLE,
        AiCoverage.INVALID_OUTPUT,
        AiCoverage.EGRESS_BLOCKED,
    )
    if degraded_ai and payload.status != AnalysisStatus.FAILED:
        i5_ok = payload.status == AnalysisStatus.PARTIAL and payload.assessment.verdict != Verdict.COMPLIANT
        i5_detail = (
            f"Degraded AI ({payload.ai_coverage}) cleanly handled as {payload.status}/{payload.assessment.verdict}"
            if i5_ok
            else f"Degraded AI ({payload.ai_coverage}) yielded {payload.status}/{payload.assessment.verdict}"
        )
    else:
        i5_ok = True
        i5_detail = f"AI coverage {payload.ai_coverage} consistent with status {payload.status}"
    results.append(InvariantResultItem(invariant="I5_AI_FAILURE_NEVER_COMPLIANT", passed=i5_ok, detail=i5_detail))

    # I6: PII redacted before external LLM.
    if payload.ai_coverage == AiCoverage.FULL:
        leaked_types = scan_for_unredacted_pii(payload.transcript)
        i6_ok = payload.egress_pii_clean and len(leaked_types) == 0
        i6_detail = (
            "RedactedTranscript verified clean before LLM call"
            if i6_ok
            else f"Unredacted PII types detected before LLM: {leaked_types}"
        )
    else:
        i6_ok = payload.egress_pii_clean
        i6_detail = "No external LLM call made with unredacted PII" if i6_ok else "Egress PII guard flagged transcript"
    results.append(InvariantResultItem(invariant="I6_PII_REDACTED_BEFORE_LLM", passed=i6_ok, detail=i6_detail))

    # I7: Failed or incomplete analysis is never marked compliant.
    if payload.assessment.verdict == Verdict.COMPLIANT:
        i7_ok = payload.status == AnalysisStatus.COMPLETED and len(payload.violations) == 0
    elif payload.status == AnalysisStatus.FAILED:
        i7_ok = payload.assessment.verdict == Verdict.INCOMPLETE and payload.assessment.risk_score is None
    else:
        i7_ok = payload.status in (AnalysisStatus.COMPLETED, AnalysisStatus.PARTIAL) and payload.finished_at is not None
    i7_detail = (
        f"Terminal status {payload.status} aligned with verdict {payload.assessment.verdict}"
        if i7_ok
        else f"Invalid status/verdict pair: {payload.status}/{payload.assessment.verdict}"
    )
    results.append(InvariantResultItem(invariant="I7_INCOMPLETE_NEVER_COMPLIANT", passed=i7_ok, detail=i7_detail))

    # I8: Every terminal analysis has a terminal audit event in the same transaction.
    expected_terminal_events = {"ANALYSIS_COMPLETED", "ANALYSIS_PARTIAL", "ANALYSIS_FAILED"}
    i8_ok = any(ev in expected_terminal_events for ev in payload.audit_event_types)
    i8_detail = (
        "Terminal audit event staged in transaction"
        if i8_ok
        else "Missing terminal audit event in transaction"
    )
    results.append(InvariantResultItem(invariant="I8_TERMINAL_ANALYSIS_AUDITED", passed=i8_ok, detail=i8_detail))

    # I9: Failed reprocess must not overwrite prior good current_analysis_id.
    if payload.status == AnalysisStatus.FAILED and payload.prior_good_analysis_exists:
        i9_ok = not payload.updating_current_analysis_pointer
        i9_detail = (
            "Prior good current_analysis_id preserved on failed reprocess"
            if i9_ok
            else "Attempted to point current_analysis_id to FAILED analysis over prior good version"
        )
    else:
        i9_ok = True
        i9_detail = "current_analysis_id update preserves history"
    results.append(InvariantResultItem(invariant="I9_REPROCESS_PRESERVES_HISTORY", passed=i9_ok, detail=i9_detail))

    for item in results:
        if not item.passed:
            raise InvariantViolationError(item.invariant, item.detail, results)

    return results


AUDIT_QUERIES: list[tuple[str, str, str]] = [
    (
        "I1_duplicate_natural_keys",
        "Duplicate (source_system, external_call_id) rows in calls",
        """
        SELECT COUNT(*) FROM (
            SELECT source_system, external_call_id
            FROM calls
            GROUP BY source_system, external_call_id
            HAVING COUNT(*) > 1
        ) dup
        """,
    ),
    (
        "I1_duplicate_incidents",
        "Calls with more than one incident row",
        """
        SELECT COUNT(*) FROM (
            SELECT call_id FROM incidents GROUP BY call_id HAVING COUNT(*) > 1
        ) dup
        """,
    ),
    (
        "I2_critical_det_not_non_compliant",
        "Analyses with critical deterministic violation whose verdict != NON_COMPLIANT or score < 75",
        """
        SELECT COUNT(DISTINCT ca.id)
        FROM call_analyses ca
        JOIN violations v ON v.analysis_id = ca.id
        JOIN policies p ON p.id = v.policy_id
        WHERE v.source = 'DETERMINISTIC'
          AND p.is_critical = true
          AND ca.status IN ('COMPLETED', 'PARTIAL')
          AND (ca.verdict <> 'NON_COMPLIANT' OR ca.risk_score IS NULL OR ca.risk_score < 75)
        """,
    ),
    (
        "I3_violations_without_evidence",
        "Violations lacking valid SPAN or ABSENCE evidence",
        """
        SELECT COUNT(*) FROM violations
        WHERE NOT (
            (evidence_type = 'SPAN' AND evidence_turn_index IS NOT NULL AND evidence_start IS NOT NULL AND evidence_end > evidence_start AND length(evidence_text) > 0)
            OR
            (evidence_type = 'ABSENCE' AND evidence_detail IS NOT NULL AND evidence_detail ? 'checked_turns')
        )
        """,
    ),
    (
        "I4_scores_out_of_range",
        "Analyses with risk_score outside [0, 100] or mismatched score/level nullability",
        """
        SELECT COUNT(*) FROM call_analyses
        WHERE (risk_score IS NOT NULL AND (risk_score < 0 OR risk_score > 100))
           OR ((risk_score IS NULL) <> (risk_level IS NULL))
        """,
    ),
    (
        "I7_compliant_non_completed",
        "COMPLIANT analyses whose status is not COMPLETED",
        """
        SELECT COUNT(*) FROM call_analyses
        WHERE verdict = 'COMPLIANT' AND status <> 'COMPLETED'
        """,
    ),
    (
        "I8_terminal_analyses_without_audit",
        "Terminal analyses missing a terminal audit_logs row",
        """
        SELECT COUNT(*) FROM call_analyses ca
        WHERE ca.status IN ('COMPLETED', 'PARTIAL', 'FAILED')
          AND NOT EXISTS (
              SELECT 1 FROM audit_logs al
              WHERE al.entity_type = 'analysis'
                AND al.entity_id = ca.id
                AND al.event_type IN ('ANALYSIS_COMPLETED', 'ANALYSIS_PARTIAL', 'ANALYSIS_FAILED')
          )
        """,
    ),
    (
        "I9_current_failed_with_prior_good",
        "Calls whose current_analysis_id points to a FAILED analysis while an earlier COMPLETED/PARTIAL exists",
        """
        SELECT COUNT(*) FROM calls c
        JOIN call_analyses cur ON cur.id = c.current_analysis_id
        WHERE cur.status = 'FAILED'
          AND EXISTS (
              SELECT 1 FROM call_analyses prev
              WHERE prev.call_id = c.id
                AND prev.id <> cur.id
                AND prev.status IN ('COMPLETED', 'PARTIAL')
          )
        """,
    ),
    (
        "I10_expired_leased_jobs",
        "Jobs still marked LEASED past lease_expires_at",
        """
        SELECT COUNT(*) FROM processing_jobs
        WHERE status = 'LEASED' AND lease_expires_at < now()
        """,
    ),
]


def run_db_invariant_audit(session: Session) -> list[dict[str, object]]:
    """Execute all live SQL invariant audit queries against PostgreSQL."""
    checks: list[dict[str, object]] = []
    for name, description, sql in AUDIT_QUERIES:
        count = int(session.execute(text(sql)).scalar_one())
        checks.append(
            {
                "name": name,
                "description": description,
                "violation_count": count,
                "passed": count == 0,
            }
        )
    return checks
