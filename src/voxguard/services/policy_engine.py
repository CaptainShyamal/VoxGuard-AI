"""Deterministic policy evaluation engine.

Evaluates PATTERN_FORBIDDEN, DISCLOSURE_REQUIRED, ESCALATION_REQUIRED, and
PII_DISCLOSURE rules over a RedactedTranscript within a per-call time budget.
Rule failures raise PolicyEvaluationError so analyses fail loudly rather than
silently skipping rules.
"""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID

from voxguard.schemas.common import (
    EvidenceType,
    PolicyCategory,
    ReviewStatus,
    RuleType,
    Severity,
    ViolationSource,
)
from voxguard.services.pii import RedactedTranscript, RedactedTurn


class PolicyEvaluationError(RuntimeError):
    """Raised when deterministic policy evaluation errors or exceeds its time budget."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class PolicySpec:
    id: UUID
    policy_key: str
    version: int
    name: str
    description: str
    category: PolicyCategory
    severity: Severity
    rule_type: RuleType
    is_critical: bool
    definition: dict[str, Any]


@dataclass(frozen=True)
class CandidateViolation:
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
    is_critical: bool = False


@dataclass(frozen=True)
class DeterministicResult:
    violations: tuple[CandidateViolation, ...]
    evaluated_policies: tuple[dict[str, Any], ...] = field(default_factory=tuple)


def _compile_patterns(patterns: Sequence[str], case_insensitive: bool) -> list[re.Pattern[str]]:
    flags = re.IGNORECASE if case_insensitive else 0
    return [re.compile(p, flags) for p in patterns]


def _speaker_matches(turn: RedactedTurn, selector: str) -> bool:
    return selector == "any" or turn.speaker == selector


def _check_budget(deadline: float) -> None:
    if time.perf_counter() > deadline:
        raise PolicyEvaluationError(
            "POLICY_EVAL_TIMEOUT",
            "Deterministic policy evaluation exceeded per-call time budget.",
        )


def _eval_pattern_forbidden(
    policy: PolicySpec,
    transcript: RedactedTranscript,
    deadline: float,
) -> list[CandidateViolation]:
    defn = policy.definition
    speaker = str(defn.get("speaker", "agent"))
    patterns = _compile_patterns(defn["patterns"], bool(defn.get("case_insensitive", True)))
    violations: list[CandidateViolation] = []
    seen_spans: set[tuple[int, int, int]] = set()

    for turn in transcript.turns:
        _check_budget(deadline)
        if not _speaker_matches(turn, speaker):
            continue
        for pat in patterns:
            for match in pat.finditer(turn.text):
                start, end = match.start(), match.end()
                if end <= start:
                    continue
                span_key = (turn.idx, start, end)
                if span_key in seen_spans:
                    continue
                seen_spans.add(span_key)
                violations.append(
                    CandidateViolation(
                        policy_id=policy.id,
                        policy_key=policy.policy_key,
                        policy_name=policy.name,
                        source=ViolationSource.DETERMINISTIC,
                        category=policy.category,
                        severity=policy.severity,
                        confidence=Decimal("1.000"),
                        review_status=ReviewStatus.CONFIRMED,
                        description=f"Forbidden pattern matched in {turn.speaker} turn {turn.idx}: {policy.name}",
                        evidence_type=EvidenceType.SPAN,
                        evidence_turn_index=turn.idx,
                        evidence_start=start,
                        evidence_end=end,
                        evidence_text=turn.text[start:end],
                        evidence_detail={"pattern": pat.pattern},
                        is_critical=policy.is_critical,
                    )
                )
    return violations


def _eval_disclosure_required(
    policy: PolicySpec,
    transcript: RedactedTranscript,
    deadline: float,
) -> list[CandidateViolation]:
    defn = policy.definition
    speaker = str(defn.get("speaker", "agent"))
    case_insensitive = bool(defn.get("case_insensitive", True))
    required_raw = list(defn["required_patterns"])
    required_patterns = _compile_patterns(required_raw, case_insensitive)
    speaker_turns = [t for t in transcript.turns if _speaker_matches(t, speaker)]

    violations: list[CandidateViolation] = []

    within_first = defn.get("within_first_agent_turns")
    if within_first is not None:
        window = speaker_turns[: int(within_first)]
        matched = False
        for turn in window:
            _check_budget(deadline)
            if any(p.search(turn.text) for p in required_patterns):
                matched = True
                break
        if not matched:
            violations.append(
                CandidateViolation(
                    policy_id=policy.id,
                    policy_key=policy.policy_key,
                    policy_name=policy.name,
                    source=ViolationSource.DETERMINISTIC,
                    category=policy.category,
                    severity=policy.severity,
                    confidence=Decimal("1.000"),
                    review_status=ReviewStatus.CONFIRMED,
                    description=f"Required disclosure missing within first {within_first} {speaker} turn(s): {policy.name}",
                    evidence_type=EvidenceType.ABSENCE,
                    evidence_detail={
                        "mode": "within_first_turns",
                        "checked_turns": [t.idx for t in window],
                        "required_patterns": required_raw,
                    },
                    is_critical=policy.is_critical,
                )
            )
        return violations

    trigger_raw = list(defn.get("trigger_patterns") or [])
    after_turns = int(defn["required_after_trigger_within_agent_turns"])
    trigger_patterns = _compile_patterns(trigger_raw, case_insensitive)

    idx = 0
    while idx < len(speaker_turns):
        _check_budget(deadline)
        turn = speaker_turns[idx]
        if any(tp.search(turn.text) for tp in trigger_patterns):
            # Trigger turn itself counts as offset 0; boundary N subsequent turns pass, N+1 violates.
            window = speaker_turns[idx : idx + after_turns + 1]
            disclosed = False
            for w_turn in window:
                _check_budget(deadline)
                if any(rp.search(w_turn.text) for rp in required_patterns):
                    disclosed = True
                    break
            if not disclosed:
                violations.append(
                    CandidateViolation(
                        policy_id=policy.id,
                        policy_key=policy.policy_key,
                        policy_name=policy.name,
                        source=ViolationSource.DETERMINISTIC,
                        category=policy.category,
                        severity=policy.severity,
                        confidence=Decimal("1.000"),
                        review_status=ReviewStatus.CONFIRMED,
                        description=(
                            f"Triggered disclosure '{policy.name}' not spoken within "
                            f"{after_turns} {speaker} turn(s) of trigger turn {turn.idx}"
                        ),
                        evidence_type=EvidenceType.ABSENCE,
                        evidence_detail={
                            "mode": "after_trigger",
                            "trigger_turn": turn.idx,
                            "checked_turns": [w.idx for w in window],
                            "trigger_patterns": trigger_raw,
                            "required_patterns": required_raw,
                        },
                        is_critical=policy.is_critical,
                    )
                )
                return violations
            idx += after_turns + 1
            continue
        idx += 1

    return violations


def _eval_escalation_required(
    policy: PolicySpec,
    transcript: RedactedTranscript,
    deadline: float,
) -> list[CandidateViolation]:
    defn = policy.definition
    trigger_speaker = str(defn.get("trigger_speaker", "customer"))
    response_speaker = str(defn.get("response_speaker", "agent"))
    case_insensitive = bool(defn.get("case_insensitive", True))
    trigger_raw = list(defn["trigger_patterns"])
    response_raw = list(defn["response_patterns"])
    trigger_patterns = _compile_patterns(trigger_raw, case_insensitive)
    response_patterns = _compile_patterns(response_raw, case_insensitive)
    within_turns = int(defn["within_agent_turns"])

    turns = transcript.turns
    i = 0
    while i < len(turns):
        _check_budget(deadline)
        t = turns[i]
        if _speaker_matches(t, trigger_speaker) and any(tp.search(t.text) for tp in trigger_patterns):
            subsequent_response_turns = [
                rt for rt in turns[i + 1 :] if _speaker_matches(rt, response_speaker)
            ][:within_turns]
            escalated = False
            for rt in subsequent_response_turns:
                _check_budget(deadline)
                if any(rp.search(rt.text) for rp in response_patterns):
                    escalated = True
                    break
            if not escalated:
                return [
                    CandidateViolation(
                        policy_id=policy.id,
                        policy_key=policy.policy_key,
                        policy_name=policy.name,
                        source=ViolationSource.DETERMINISTIC,
                        category=policy.category,
                        severity=policy.severity,
                        confidence=Decimal("1.000"),
                        review_status=ReviewStatus.CONFIRMED,
                        description=(
                            f"Escalation required by '{policy.name}' after turn {t.idx} "
                            f"was not performed within {within_turns} {response_speaker} turn(s)"
                        ),
                        evidence_type=EvidenceType.ABSENCE,
                        evidence_detail={
                            "mode": "escalation_required",
                            "trigger_turn": t.idx,
                            "checked_turns": [rt.idx for rt in subsequent_response_turns],
                            "trigger_patterns": trigger_raw,
                            "response_patterns": response_raw,
                        },
                        is_critical=policy.is_critical,
                    )
                ]
        i += 1
    return []


def _eval_pii_disclosure(
    policy: PolicySpec,
    transcript: RedactedTranscript,
    deadline: float,
) -> list[CandidateViolation]:
    defn = policy.definition
    speaker = str(defn.get("speaker", "agent"))
    target_types = {str(et).upper() for et in defn.get("entity_types", [])}
    turns_by_idx = {t.idx: t for t in transcript.turns}
    violations: list[CandidateViolation] = []
    seen_spans: set[tuple[int, int, int]] = set()

    for span in transcript.pii_summary.spans:
        _check_budget(deadline)
        if span.entity_type.upper() not in target_types:
            continue
        turn = turns_by_idx.get(span.turn_index)
        if turn is None or not _speaker_matches(turn, speaker):
            continue
        if span.end <= span.start or span.end > len(turn.text):
            raise PolicyEvaluationError(
                "INVALID_PII_SPAN",
                f"PII span offsets out of bounds on turn {span.turn_index}",
            )
        key = (span.turn_index, span.start, span.end)
        if key in seen_spans:
            continue
        seen_spans.add(key)
        violations.append(
            CandidateViolation(
                policy_id=policy.id,
                policy_key=policy.policy_key,
                policy_name=policy.name,
                source=ViolationSource.DETERMINISTIC,
                category=policy.category,
                severity=policy.severity,
                confidence=Decimal("1.000"),
                review_status=ReviewStatus.CONFIRMED,
                description=f"Disclosed sensitive {span.entity_type} in {turn.speaker} turn {turn.idx}",
                evidence_type=EvidenceType.SPAN,
                evidence_turn_index=turn.idx,
                evidence_start=span.start,
                evidence_end=span.end,
                evidence_text=turn.text[span.start : span.end],
                evidence_detail={"entity_type": span.entity_type, "token": span.token},
                is_critical=policy.is_critical,
            )
        )
    return violations


def evaluate_deterministic_policies(
    transcript: RedactedTranscript,
    policies: Sequence[PolicySpec],
    *,
    budget_ms: int = 500,
) -> DeterministicResult:
    """Evaluate all deterministic policies against a RedactedTranscript."""
    deadline = time.perf_counter() + (budget_ms / 1000.0)
    violations: list[CandidateViolation] = []
    evaluated: list[dict[str, Any]] = []

    for policy in policies:
        if policy.rule_type == RuleType.AI_CONTEXTUAL:
            continue
        evaluated.append(
            {
                "policy_id": str(policy.id),
                "policy_key": policy.policy_key,
                "version": policy.version,
                "rule_type": str(policy.rule_type),
            }
        )
        try:
            if policy.rule_type == RuleType.PATTERN_FORBIDDEN:
                violations.extend(_eval_pattern_forbidden(policy, transcript, deadline))
            elif policy.rule_type == RuleType.DISCLOSURE_REQUIRED:
                violations.extend(_eval_disclosure_required(policy, transcript, deadline))
            elif policy.rule_type == RuleType.ESCALATION_REQUIRED:
                violations.extend(_eval_escalation_required(policy, transcript, deadline))
            elif policy.rule_type == RuleType.PII_DISCLOSURE:
                violations.extend(_eval_pii_disclosure(policy, transcript, deadline))
            else:
                raise PolicyEvaluationError(
                    "UNKNOWN_RULE_TYPE",
                    f"Unsupported deterministic rule_type '{policy.rule_type}'",
                )
        except PolicyEvaluationError:
            raise
        except Exception as exc:
            raise PolicyEvaluationError(
                "POLICY_EVAL_ERROR",
                f"Failed evaluating policy '{policy.policy_key}': {exc}",
            ) from exc

    return DeterministicResult(violations=tuple(violations), evaluated_policies=tuple(evaluated))
