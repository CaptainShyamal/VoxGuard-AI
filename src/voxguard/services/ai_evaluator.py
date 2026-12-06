"""AI contextual evaluation orchestrator.

Enforces Invariant I5 (malformed AI output never becomes COMPLIANT) and
Invariant I6 (egress PII guard before any external call), validates schema
strictly, verifies evidence substrings, and caps severity per policy.
"""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from voxguard.llm.base import (
    LLMProvider,
    LLMRateLimitError,
    LLMResponseError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from voxguard.schemas.common import (
    SEVERITY_ORDER,
    AiCoverage,
    EvidenceType,
    ReviewStatus,
    RuleType,
    Severity,
    ViolationSource,
)
from voxguard.services.pii import RedactedTranscript, scan_for_unredacted_pii
from voxguard.services.policy_engine import CandidateViolation, PolicySpec


class AiFindingSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_key: str = Field(min_length=1, max_length=64)
    turn_index: int = Field(ge=0)
    evidence_quote: str = Field(min_length=1, max_length=2000)
    severity: Severity
    confidence: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    explanation: str = Field(min_length=1, max_length=1000)


class AiEvaluationPayloadSchema(BaseModel):
    """Strict output schema; extra keys and missing 'findings' key (e.g. {}) are rejected."""

    model_config = ConfigDict(extra="forbid")

    findings: list[AiFindingSchema] = Field(max_length=100)


@dataclass(frozen=True)
class AiEvaluationResult:
    ai_coverage: AiCoverage
    violations: tuple[CandidateViolation, ...] = ()
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_prompt_version: str | None = None
    llm_latency_ms: int | None = None
    llm_findings_meta: dict[str, Any] = field(default_factory=dict)
    egress_pii_clean: bool = True
    error_detail: str | None = None


def _cap_severity(reported: Severity, max_allowed: Severity) -> Severity:
    if SEVERITY_ORDER[reported] <= SEVERITY_ORDER[max_allowed]:
        return reported
    return max_allowed


def _parse_strict_ai_json(raw_text: str) -> AiEvaluationPayloadSchema:
    stripped = raw_text.strip()
    # Reject markdown-fenced JSON or prose wrappers explicitly (U-12).
    if not stripped.startswith("{") or not stripped.endswith("}"):
        raise ValueError("LLM output must be a raw JSON object without markdown fences or prose")
    parsed = json.loads(stripped)
    if not isinstance(parsed, dict):
        raise ValueError("LLM output JSON root must be an object")
    return AiEvaluationPayloadSchema.model_validate(parsed)


async def evaluate_contextual_policies(
    transcript: RedactedTranscript,
    policies: Sequence[PolicySpec],
    provider: LLMProvider,
    *,
    max_retries: int = 1,
    confidence_threshold: Decimal = Decimal("0.70"),
    backoff_base_seconds: float = 0.5,
) -> AiEvaluationResult:
    """Run AI contextual evaluation with egress guard, retries, and quote verification."""
    if not isinstance(transcript, RedactedTranscript):
        raise TypeError("evaluate_contextual_policies requires a RedactedTranscript")

    ai_policies = [p for p in policies if p.rule_type == RuleType.AI_CONTEXTUAL]
    if not ai_policies:
        return AiEvaluationResult(
            ai_coverage=AiCoverage.NOT_REQUIRED,
            llm_provider=provider.provider_name,
            llm_model=provider.model_name,
            llm_findings_meta={"status": "skipped", "reason": "no_ai_policies_enabled"},
        )

    leaked_types = scan_for_unredacted_pii(transcript)
    if leaked_types:
        return AiEvaluationResult(
            ai_coverage=AiCoverage.EGRESS_BLOCKED,
            llm_provider=provider.provider_name,
            llm_model=provider.model_name,
            egress_pii_clean=False,
            llm_findings_meta={"egress_blocked_entity_types": leaked_types},
            error_detail=f"Egress PII guard blocked outbound LLM call: {', '.join(leaked_types)}",
        )

    if not provider.is_configured:
        return AiEvaluationResult(
            ai_coverage=AiCoverage.UNAVAILABLE,
            llm_provider=provider.provider_name,
            llm_model=provider.model_name,
            llm_findings_meta={"status": "unavailable"},
            error_detail="LLM provider is disabled or unconfigured",
        )

    policies_by_key = {p.policy_key: p for p in ai_policies}
    turns_by_idx = {t.idx: t for t in transcript.turns}

    last_coverage = AiCoverage.UNAVAILABLE
    last_error = "LLM evaluation failed"
    total_attempts = 1 + max(0, max_retries)
    rate_limit_extra_attempts = 2
    attempt = 0

    while attempt < total_attempts:
        attempt += 1
        try:
            raw_res = await provider.evaluate(transcript, ai_policies)
            parsed = _parse_strict_ai_json(raw_res.raw_text)
        except LLMTimeoutError as exc:
            last_coverage = AiCoverage.TIMEOUT
            last_error = str(exc)
        except LLMRateLimitError as exc:
            last_coverage = AiCoverage.UNAVAILABLE
            last_error = str(exc)
            if rate_limit_extra_attempts > 0:
                rate_limit_extra_attempts -= 1
                total_attempts += 1
        except LLMUnavailableError as exc:
            last_coverage = AiCoverage.UNAVAILABLE
            last_error = str(exc)
        except (LLMResponseError, json.JSONDecodeError, ValidationError, ValueError) as exc:
            last_coverage = AiCoverage.INVALID_OUTPUT
            last_error = f"Malformed AI output: {exc}"
        else:
            accepted: list[CandidateViolation] = []
            rejected_quote_count = 0
            rejected_unknown_policy = 0
            seen_spans: set[tuple[str, int, int, int]] = set()

            for item in parsed.findings:
                policy = policies_by_key.get(item.policy_key)
                if policy is None:
                    rejected_unknown_policy += 1
                    continue

                turn = turns_by_idx.get(item.turn_index)
                if turn is None:
                    rejected_quote_count += 1
                    continue

                start = turn.text.find(item.evidence_quote)
                if start == -1:
                    rejected_quote_count += 1
                    continue
                end = start + len(item.evidence_quote)

                span_key = (policy.policy_key, turn.idx, start, end)
                if span_key in seen_spans:
                    continue
                seen_spans.add(span_key)

                raw_max_sev = policy.definition.get("max_severity", policy.severity.value)
                max_sev = Severity(str(raw_max_sev))
                effective_sev = _cap_severity(item.severity, max_sev)
                conf = item.confidence.quantize(Decimal("0.001"))
                review_status = (
                    ReviewStatus.CONFIRMED if conf >= confidence_threshold else ReviewStatus.NEEDS_REVIEW
                )

                accepted.append(
                    CandidateViolation(
                        policy_id=policy.id,
                        policy_key=policy.policy_key,
                        policy_name=policy.name,
                        source=ViolationSource.AI,
                        category=policy.category,
                        severity=effective_sev,
                        confidence=conf,
                        review_status=review_status,
                        description=item.explanation,
                        evidence_type=EvidenceType.SPAN,
                        evidence_turn_index=turn.idx,
                        evidence_start=start,
                        evidence_end=end,
                        evidence_text=turn.text[start:end],
                        evidence_detail={
                            "reported_severity": item.severity.value,
                            "capped_severity": effective_sev.value,
                            "prompt_version": raw_res.prompt_version,
                        },
                        is_critical=False,
                    )
                )

            return AiEvaluationResult(
                ai_coverage=AiCoverage.FULL,
                violations=tuple(accepted),
                llm_provider=raw_res.provider,
                llm_model=raw_res.model,
                llm_prompt_version=raw_res.prompt_version,
                llm_latency_ms=raw_res.latency_ms,
                llm_findings_meta={
                    "raw_count": len(parsed.findings),
                    "accepted_count": len(accepted),
                    "rejected_unverified_quote_count": rejected_quote_count,
                    "rejected_unknown_policy_count": rejected_unknown_policy,
                },
            )

        if attempt < total_attempts:
            delay = backoff_base_seconds * (2 ** (attempt - 1)) + random.uniform(0.0, 0.25)
            await asyncio.sleep(delay)

    return AiEvaluationResult(
        ai_coverage=last_coverage,
        llm_provider=provider.provider_name,
        llm_model=provider.model_name,
        llm_findings_meta={"attempts": attempt, "error_coverage": last_coverage.value},
        error_detail=last_error,
    )
