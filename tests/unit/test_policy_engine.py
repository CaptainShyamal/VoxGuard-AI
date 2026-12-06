"""Unit tests U-06, U-07, U-08 for deterministic policy engine."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from voxguard.schemas.calls import TurnInput
from voxguard.schemas.common import EvidenceType, PolicyCategory, RuleType, Severity
from voxguard.services.pii import redact_transcript
from voxguard.services.policy_engine import (
    PolicyEvaluationError,
    PolicySpec,
    evaluate_deterministic_policies,
)
from voxguard.services.preprocessing import preprocess_turns


def _load_default_policies() -> list[PolicySpec]:
    raw = json.loads(Path("data/policies.default.json").read_text(encoding="utf-8"))
    specs: list[PolicySpec] = []
    for i, p in enumerate(raw["policies"]):
        specs.append(
            PolicySpec(
                id=uuid.UUID(int=i + 1),
                policy_key=p["policy_key"],
                version=p["version"],
                name=p["name"],
                description=p.get("description", ""),
                category=PolicyCategory(p["category"]),
                severity=Severity(p["severity"]),
                rule_type=RuleType(p["rule_type"]),
                is_critical=bool(p.get("is_critical", False)),
                definition=p["definition"],
            )
        )
    return specs


def test_u06_rule_types_and_offsets() -> None:
    policies = _load_default_policies()
    transcript = redact_transcript(
        preprocess_turns(
            [
                TurnInput(speaker="agent", text="This call may be recorded."),
                TurnInput(speaker="agent", text="We guarantee returns of 15% and your OTP is 123456."),
            ]
        )
    )
    res = evaluate_deterministic_policies(transcript, policies)
    keys = {v.policy_key for v in res.violations}
    assert "FIN-GUARANTEE-001" in keys
    assert "PII-DISCLOSURE-001" in keys

    for v in res.violations:
        if v.evidence_type == EvidenceType.SPAN:
            t_text = transcript.turns[v.evidence_turn_index].text  # type: ignore[index]
            assert t_text[v.evidence_start : v.evidence_end] == v.evidence_text


def test_u07_window_boundaries_disclosure_and_escalation() -> None:
    policies = _load_default_policies()
    esc = [p for p in policies if p.policy_key == "ESC-001"]  # within_agent_turns = 2

    # Boundary N=2 passes
    t_pass = redact_transcript(
        preprocess_turns(
            [
                TurnInput(speaker="customer", text="I am going to consumer court."),
                TurnInput(speaker="agent", text="Let me check your file."),
                TurnInput(speaker="agent", text="I am transferring you to a supervisor now."),
            ]
        )
    )
    assert evaluate_deterministic_policies(t_pass, esc).violations == ()

    # Boundary N+1=3 violates
    t_fail = redact_transcript(
        preprocess_turns(
            [
                TurnInput(speaker="customer", text="I am going to consumer court."),
                TurnInput(speaker="agent", text="Turn 1 unrelated."),
                TurnInput(speaker="agent", text="Turn 2 unrelated."),
                TurnInput(speaker="agent", text="I will transfer you to a supervisor."),
            ]
        )
    )
    res_fail = evaluate_deterministic_policies(t_fail, esc)
    assert len(res_fail.violations) == 1
    assert res_fail.violations[0].evidence_type == EvidenceType.ABSENCE

    # Triggered market risk disclosure within N=3 subsequent turns
    disc2 = [p for p in policies if p.policy_key == "DISC-REQ-002"]
    t_disc_ok = redact_transcript(
        preprocess_turns(
            [
                TurnInput(speaker="agent", text="We have mutual fund plans."),
                TurnInput(speaker="agent", text="Filler 1."),
                TurnInput(speaker="agent", text="Filler 2."),
                TurnInput(speaker="agent", text="Mutual funds are subject to market risks."),
            ]
        )
    )
    assert evaluate_deterministic_policies(t_disc_ok, disc2).violations == ()

    t_disc_late = redact_transcript(
        preprocess_turns(
            [
                TurnInput(speaker="agent", text="We have mutual fund plans."),
                TurnInput(speaker="agent", text="Filler 1."),
                TurnInput(speaker="agent", text="Filler 2."),
                TurnInput(speaker="agent", text="Filler 3."),
                TurnInput(speaker="agent", text="Mutual funds are subject to market risks."),
            ]
        )
    )
    assert len(evaluate_deterministic_policies(t_disc_late, disc2).violations) == 1


def test_u08_dynamic_policy_from_data_and_budget() -> None:
    custom_policy = PolicySpec(
        id=uuid.uuid4(),
        policy_key="COMP-001",
        version=1,
        name="No competitor disparagement",
        description="Dynamic policy loaded from data",
        category=PolicyCategory.MISLEADING_FINANCIAL_CLAIM,
        severity=Severity.MEDIUM,
        rule_type=RuleType.PATTERN_FORBIDDEN,
        is_critical=False,
        definition={"speaker": "agent", "patterns": [r"\bbankrupt\s+competitor\b"], "case_insensitive": True},
    )
    t = redact_transcript(
        preprocess_turns([TurnInput(speaker="agent", text="Do not trust that bankrupt competitor.")])
    )
    res = evaluate_deterministic_policies(t, [custom_policy])
    assert len(res.violations) == 1
    assert res.violations[0].policy_key == "COMP-001"

    with pytest.raises(PolicyEvaluationError):
        evaluate_deterministic_policies(t, [custom_policy], budget_ms=0)
