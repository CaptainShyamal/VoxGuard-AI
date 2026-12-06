"""Unit tests U-11..U-15 for AI evaluator schema, quote verification, retries, and capping."""

from __future__ import annotations

import json
import uuid
from decimal import Decimal

import pytest
from tests.conftest import FakeProvider

from voxguard.llm.base import LLMRateLimitError, LLMTimeoutError
from voxguard.schemas.calls import TurnInput
from voxguard.schemas.common import AiCoverage, PolicyCategory, RuleType, Severity, ViolationSource
from voxguard.services.ai_evaluator import evaluate_contextual_policies
from voxguard.services.pii import PiiSummary, RedactedTranscript, RedactedTurn, redact_transcript
from voxguard.services.policy_engine import PolicySpec
from voxguard.services.preprocessing import preprocess_turns


def _ai_policy(max_sev: Severity = Severity.HIGH) -> PolicySpec:
    return PolicySpec(
        id=uuid.uuid4(),
        policy_key="AI-CTX-001",
        version=1,
        name="Implicit guarantees",
        description="",
        category=PolicyCategory.CONTEXT_DEPENDENT,
        severity=Severity.HIGH,
        rule_type=RuleType.AI_CONTEXTUAL,
        is_critical=False,
        definition={
            "instruction": "Find implicit guarantees.",
            "max_severity": max_sev.value,
            "requires_evidence_quote": True,
        },
    )


def _sample_redacted() -> RedactedTranscript:
    return redact_transcript(
        preprocess_turns(
            [
                TurnInput(speaker="agent", text="This call may be recorded."),
                TurnInput(speaker="agent", text="Nobody in your position has ever lost money with us."),
            ]
        )
    )


async def test_u11_and_u15_valid_quote_and_severity_cap() -> None:
    transcript = _sample_redacted()
    policy = _ai_policy(max_sev=Severity.MEDIUM)
    payload = json.dumps(
        {
            "findings": [
                {
                    "policy_key": "AI-CTX-001",
                    "turn_index": 1,
                    "evidence_quote": "Nobody in your position has ever lost money",
                    "severity": "CRITICAL",  # exceeds max_severity=MEDIUM
                    "confidence": 0.91,
                    "explanation": "Implicitly promises no loss.",
                }
            ]
        }
    )
    res = await evaluate_contextual_policies(
        transcript, [policy], FakeProvider(responses=[payload]), backoff_base_seconds=0.0
    )
    assert res.ai_coverage == AiCoverage.FULL
    assert len(res.violations) == 1
    v = res.violations[0]
    assert v.source == ViolationSource.AI
    assert v.severity == Severity.MEDIUM  # capped!
    assert v.confidence == Decimal("0.910")
    assert transcript.turns[1].text[v.evidence_start : v.evidence_end] == v.evidence_text


@pytest.mark.parametrize(
    "bad_output",
    [
        "{",  # truncated
        '{"findings": "not-a-list"}',  # wrong type
        '{"findings": [], "extra_field": 1}',  # extra key
        "{}",  # empty object missing findings
        "No violations found in this transcript.",  # prose
        '```json\n{"findings": []}\n```',  # markdown fenced JSON
    ],
)
async def test_u12_malformed_outputs_become_invalid_output(bad_output: str) -> None:
    res = await evaluate_contextual_policies(
        _sample_redacted(),
        [_ai_policy()],
        FakeProvider(responses=[bad_output, bad_output]),
        max_retries=1,
        backoff_base_seconds=0.0,
    )
    assert res.ai_coverage == AiCoverage.INVALID_OUTPUT
    assert res.violations == ()


async def test_u13_fabricated_quote_dropped() -> None:
    payload = json.dumps(
        {
            "findings": [
                {
                    "policy_key": "AI-CTX-001",
                    "turn_index": 1,
                    "evidence_quote": "completely fabricated phrase not in transcript",
                    "severity": "HIGH",
                    "confidence": 0.88,
                    "explanation": "Fabricated.",
                }
            ]
        }
    )
    res = await evaluate_contextual_policies(
        _sample_redacted(), [_ai_policy()], FakeProvider(responses=[payload]), backoff_base_seconds=0.0
    )
    assert res.ai_coverage == AiCoverage.FULL
    assert res.violations == ()
    assert res.llm_findings_meta["rejected_unverified_quote_count"] == 1


async def test_u14_timeout_rate_limit_and_disabled() -> None:
    res_to = await evaluate_contextual_policies(
        _sample_redacted(),
        [_ai_policy()],
        FakeProvider(responses=[LLMTimeoutError("timed out"), LLMTimeoutError("timed out")]),
        max_retries=1,
        backoff_base_seconds=0.0,
    )
    assert res_to.ai_coverage == AiCoverage.TIMEOUT

    # 429 once then succeeds
    res_429 = await evaluate_contextual_policies(
        _sample_redacted(),
        [_ai_policy()],
        FakeProvider(responses=[LLMRateLimitError("429"), '{"findings": []}']),
        max_retries=1,
        backoff_base_seconds=0.0,
    )
    assert res_429.ai_coverage == AiCoverage.FULL

    # Disabled provider
    res_off = await evaluate_contextual_policies(
        _sample_redacted(),
        [_ai_policy()],
        FakeProvider(configured=False),
        backoff_base_seconds=0.0,
    )
    assert res_off.ai_coverage == AiCoverage.UNAVAILABLE

    # Egress guard catches leaked PII even inside a spoofed RedactedTranscript
    unredacted = RedactedTranscript(
        turns=(RedactedTurn(idx=0, speaker="agent", text="Card 4111 1111 1111 1111"),),
        pii_summary=PiiSummary(),
        _redacted_by_service=True,
    )
    res_egress = await evaluate_contextual_policies(
        unredacted, [_ai_policy()], FakeProvider(), backoff_base_seconds=0.0
    )
    assert res_egress.ai_coverage == AiCoverage.EGRESS_BLOCKED
    assert res_egress.egress_pii_clean is False


async def test_long_transcript_window_chunking_and_dedup() -> None:
    turns = tuple(
        RedactedTurn(
            idx=i,
            speaker="agent" if i % 2 == 0 else "customer",
            text=(
                "Nobody in your situation loses money here."
                if i == 52
                else f"Standard statement line {i} reviewed."
            ),
        )
        for i in range(70)
    )
    transcript = RedactedTranscript(turns=turns, pii_summary=PiiSummary(), _redacted_by_service=True)
    # Turn 52 falls in the overlap zone between window 0 (0..54) and window 1 (51..69).
    finding = json.dumps(
        {
            "findings": [
                {
                    "policy_key": "AI-CTX-001",
                    "turn_index": 52,
                    "evidence_quote": "Nobody in your situation loses money here.",
                    "severity": "HIGH",
                    "confidence": 0.90,
                    "explanation": "Implicit guarantee.",
                }
            ]
        }
    )
    provider = FakeProvider(responses=[finding, finding])
    res = await evaluate_contextual_policies(
        transcript, [_ai_policy()], provider, backoff_base_seconds=0.0
    )
    assert res.ai_coverage == AiCoverage.FULL
    assert res.llm_findings_meta["chunk_count"] == 2
    assert len(res.violations) == 1
    assert res.violations[0].evidence_turn_index == 52
