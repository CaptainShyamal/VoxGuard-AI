"""PostgreSQL-backed asynchronous worker pool using SKIP LOCKED job leasing.

Processes queued analysis jobs, enforces deterministic policy authority, calls
the configured LLM provider with redacted transcripts only, verifies invariants
before commit, and recovers expired worker leases cleanly.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from voxguard.config import Settings, get_settings
from voxguard.db.models import Call, CallAnalysis, Policy, ProcessingJob, ScoringProfile, Violation
from voxguard.db.session import SessionLocal
from voxguard.llm.base import LLMProvider
from voxguard.llm.disabled_provider import DisabledProvider
from voxguard.llm.groq_provider import GroqProvider
from voxguard.schemas.common import (
    AiCoverage,
    AnalysisStatus,
    PolicyCategory,
    RuleType,
    Severity,
    Verdict,
)
from voxguard.services.ai_evaluator import AiEvaluationResult, evaluate_contextual_policies
from voxguard.services.audit import record_audit_event
from voxguard.services.incidents import upsert_incident_for_analysis
from voxguard.services.invariants import (
    FinalisationCheckInput,
    InvariantViolationError,
    verify_analysis_invariants,
)
from voxguard.services.pii import PiiSummary, PiiTokenSpan, RedactedTranscript, RedactedTurn
from voxguard.services.policy_engine import (
    CandidateViolation,
    PolicyEvaluationError,
    PolicySpec,
    evaluate_deterministic_policies,
)
from voxguard.services.risk import ScoringProfileConfig, compute_risk

logger = logging.getLogger("voxguard.worker")


@dataclass(frozen=True)
class LeasedJob:
    job_id: uuid.UUID
    call_id: uuid.UUID
    analysis_id: uuid.UUID
    attempts: int
    max_attempts: int


def build_llm_provider(settings: Settings) -> LLMProvider:
    if settings.effective_llm_enabled and settings.GROQ_API_KEY is not None:
        return GroqProvider(
            api_key=settings.GROQ_API_KEY.get_secret_value(),
            model=settings.GROQ_MODEL,
            timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
            max_concurrency=settings.LLM_MAX_CONCURRENCY,
        )
    return DisabledProvider()


def _reconstruct_redacted_transcript(call_row: Call) -> RedactedTranscript:
    turns = tuple(
        RedactedTurn(
            idx=int(t["idx"]),
            speaker=str(t["speaker"]),
            text=str(t["text"]),
            offset_seconds=t.get("offset_seconds"),
        )
        for t in call_row.transcript
    )
    raw_summary = call_row.pii_summary or {}
    spans = tuple(
        PiiTokenSpan(
            entity_type=str(s["entity_type"]),
            token=str(s["token"]),
            turn_index=int(s["turn_index"]),
            start=int(s["start"]),
            end=int(s["end"]),
        )
        for s in raw_summary.get("spans", [])
    )
    summary = PiiSummary(
        total_redactions=int(raw_summary.get("total_redactions", len(spans))),
        counts={str(k): int(v) for k, v in (raw_summary.get("counts") or {}).items()},
        spans=spans,
    )
    return RedactedTranscript(turns=turns, pii_summary=summary, _redacted_by_service=True)


def reap_expired_leases(session: Session, *, actor: str = "worker:reaper") -> int:
    """Re-queue expired LEASED jobs below max_attempts or mark DEAD + FAILED."""
    reaped = 0
    with session.begin():
        expired_rows = session.execute(
            text(
                """
                SELECT pj.id, pj.call_id, pj.analysis_id, pj.attempts, pj.max_attempts
                FROM processing_jobs pj
                WHERE pj.status = 'LEASED'
                  AND pj.lease_expires_at < now()
                FOR UPDATE SKIP LOCKED
                """
            )
        ).all()

        for row in expired_rows:
            job_id = uuid.UUID(str(row[0]))
            call_id = uuid.UUID(str(row[1]))
            analysis_id = uuid.UUID(str(row[2]))
            attempts = int(row[3])
            max_attempts = int(row[4])
            reaped += 1

            if attempts < max_attempts:
                session.execute(
                    text(
                        """
                        UPDATE processing_jobs
                        SET status = 'QUEUED',
                            locked_by = NULL,
                            lease_expires_at = NULL,
                            available_at = now(),
                            last_error = 'Worker lease expired; re-queued',
                            updated_at = now()
                        WHERE id = :job_id
                        """
                    ),
                    {"job_id": job_id},
                )
                session.execute(
                    text(
                        """
                        UPDATE call_analyses
                        SET status = 'PENDING'
                        WHERE id = :analysis_id AND status = 'RUNNING'
                        """
                    ),
                    {"analysis_id": analysis_id},
                )
                record_audit_event(
                    session,
                    event_type="JOB_LEASE_EXPIRED_REQUEUED",
                    entity_type="job",
                    entity_id=job_id,
                    call_id=call_id,
                    actor=actor,
                    details={"analysis_id": str(analysis_id), "attempts": attempts},
                )
            else:
                _dead_letter_job_in_tx(
                    session,
                    job_id=job_id,
                    call_id=call_id,
                    analysis_id=analysis_id,
                    error_code="JOB_MAX_ATTEMPTS_EXHAUSTED",
                    error_detail="Worker lease expired and max_attempts exhausted",
                    actor=actor,
                )
    return reaped


def _dead_letter_job_in_tx(
    session: Session,
    *,
    job_id: uuid.UUID,
    call_id: uuid.UUID,
    analysis_id: uuid.UUID,
    error_code: str,
    error_detail: str,
    actor: str,
    invariant_results: list[dict[str, Any]] | None = None,
) -> None:
    now = datetime.now(UTC)
    session.execute(
        text(
            """
            UPDATE processing_jobs
            SET status = 'DEAD',
                locked_by = NULL,
                lease_expires_at = NULL,
                last_error = :last_error,
                updated_at = :now
            WHERE id = :job_id
            """
        ),
        {"job_id": job_id, "last_error": error_detail[:500], "now": now},
    )

    # Check if analysis is still non-terminal before updating.
    analysis_row = session.execute(
        select(CallAnalysis).where(CallAnalysis.id == analysis_id).with_for_update()
    ).scalar_one()
    if analysis_row.status in (AnalysisStatus.PENDING.value, AnalysisStatus.RUNNING.value):
        analysis_row.status = AnalysisStatus.FAILED.value
        analysis_row.verdict = Verdict.INCOMPLETE.value
        analysis_row.risk_score = None
        analysis_row.risk_level = None
        analysis_row.score_is_lower_bound = False
        analysis_row.error_code = error_code
        analysis_row.error_detail = error_detail[:1000]
        analysis_row.finished_at = now
        if invariant_results is not None:
            analysis_row.invariant_results = invariant_results

        record_audit_event(
            session,
            event_type="ANALYSIS_FAILED",
            entity_type="analysis",
            entity_id=analysis_id,
            call_id=call_id,
            actor=actor,
            details={"error_code": error_code, "error_detail": error_detail[:200]},
        )

        # Move current_analysis_id ONLY if there is no prior good analysis.
        prior_good = session.execute(
            select(CallAnalysis.id)
            .where(
                CallAnalysis.call_id == call_id,
                CallAnalysis.id != analysis_id,
                CallAnalysis.status.in_([AnalysisStatus.COMPLETED.value, AnalysisStatus.PARTIAL.value]),
            )
            .limit(1)
        ).scalar_one_or_none()
        if prior_good is None:
            call_row = session.execute(select(Call).where(Call.id == call_id).with_for_update()).scalar_one()
            if call_row.current_analysis_id is None:
                call_row.current_analysis_id = analysis_id


def lease_next_job(
    session: Session,
    *,
    worker_id: str,
    lease_seconds: int,
) -> LeasedJob | None:
    """Atomically lease one QUEUED job via FOR UPDATE SKIP LOCKED."""
    with session.begin():
        row = session.execute(
            text(
                """
                WITH next_job AS (
                    SELECT id
                    FROM processing_jobs
                    WHERE status = 'QUEUED'
                      AND available_at <= now()
                    ORDER BY available_at ASC, created_at ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                UPDATE processing_jobs pj
                SET status = 'LEASED',
                    attempts = pj.attempts + 1,
                    locked_by = :worker_id,
                    lease_expires_at = now() + make_interval(secs => :lease_seconds),
                    updated_at = now()
                FROM next_job
                WHERE pj.id = next_job.id
                RETURNING pj.id, pj.call_id, pj.analysis_id, pj.attempts, pj.max_attempts
                """
            ),
            {"worker_id": worker_id, "lease_seconds": lease_seconds},
        ).first()
        if row is None:
            return None

        leased = LeasedJob(
            job_id=uuid.UUID(str(row[0])),
            call_id=uuid.UUID(str(row[1])),
            analysis_id=uuid.UUID(str(row[2])),
            attempts=int(row[3]),
            max_attempts=int(row[4]),
        )
        now = datetime.now(UTC)
        session.execute(
            update(CallAnalysis)
            .where(
                CallAnalysis.id == leased.analysis_id,
                CallAnalysis.status.in_([AnalysisStatus.PENDING.value, AnalysisStatus.RUNNING.value]),
            )
            .values(status=AnalysisStatus.RUNNING.value, started_at=now)
        )
        record_audit_event(
            session,
            event_type="ANALYSIS_STARTED",
            entity_type="analysis",
            entity_id=leased.analysis_id,
            call_id=leased.call_id,
            actor=worker_id,
            details={"job_id": str(leased.job_id), "attempt": leased.attempts},
        )
        return leased


def _load_job_context(
    session: Session, leased: LeasedJob
) -> tuple[RedactedTranscript, ScoringProfileConfig, list[PolicySpec], bool]:
    call_row = session.execute(select(Call).where(Call.id == leased.call_id)).scalar_one()
    analysis_row = session.execute(
        select(CallAnalysis).where(CallAnalysis.id == leased.analysis_id)
    ).scalar_one()
    profile_row = session.execute(
        select(ScoringProfile).where(ScoringProfile.id == analysis_row.scoring_profile_id)
    ).scalar_one()

    policy_ids = [uuid.UUID(str(item["policy_id"])) for item in (analysis_row.policy_snapshot or [])]
    policies: list[PolicySpec] = []
    if policy_ids:
        policy_rows = (
            session.execute(select(Policy).where(Policy.id.in_(policy_ids))).scalars().all()
        )
        by_id = {p.id: p for p in policy_rows}
        for pid in policy_ids:
            p = by_id.get(pid)
            if p is not None:
                policies.append(
                    PolicySpec(
                        id=p.id,
                        policy_key=p.policy_key,
                        version=p.version,
                        name=p.name,
                        description=p.description,
                        category=PolicyCategory(p.category),
                        severity=Severity(p.severity),
                        rule_type=RuleType(p.rule_type),
                        is_critical=p.is_critical,
                        definition=p.definition,
                    )
                )

    prior_good = (
        session.execute(
            select(CallAnalysis.id)
            .where(
                CallAnalysis.call_id == leased.call_id,
                CallAnalysis.id != leased.analysis_id,
                CallAnalysis.status.in_([AnalysisStatus.COMPLETED.value, AnalysisStatus.PARTIAL.value]),
            )
            .limit(1)
        ).scalar_one_or_none()
        is not None
    )

    profile_cfg = ScoringProfileConfig.from_raw(
        severity_values=profile_row.severity_values,
        category_weights=profile_row.category_weights,
        thresholds=profile_row.thresholds,
        score_floors=profile_row.score_floors,
        ai_confidence_threshold=profile_row.ai_confidence_threshold,
    )
    transcript = _reconstruct_redacted_transcript(call_row)
    return transcript, profile_cfg, policies, prior_good


async def process_leased_job(
    leased: LeasedJob,
    *,
    worker_id: str,
    settings: Settings,
    provider: LLMProvider,
) -> None:
    """Execute deterministic + AI evaluation and finalise atomically."""
    try:
        with SessionLocal() as read_session:
            transcript, profile_cfg, policies, prior_good = _load_job_context(read_session, leased)

        det_result = evaluate_deterministic_policies(
            transcript,
            policies,
            budget_ms=settings.POLICY_EVAL_BUDGET_MS,
        )
        ai_result: AiEvaluationResult = await evaluate_contextual_policies(
            transcript,
            policies,
            provider,
            max_retries=settings.LLM_MAX_RETRIES,
            confidence_threshold=profile_cfg.ai_confidence_threshold,
        )

        degraded_ai = ai_result.ai_coverage in (
            AiCoverage.TIMEOUT,
            AiCoverage.UNAVAILABLE,
            AiCoverage.INVALID_OUTPUT,
            AiCoverage.EGRESS_BLOCKED,
        )

        error_code: str | None
        error_detail: str | None
        merged_violations: tuple[CandidateViolation, ...]
        if degraded_ai and not settings.LLM_FALLBACK_ENABLED:
            final_status = AnalysisStatus.FAILED
            error_code = f"LLM_{ai_result.ai_coverage.value}"
            error_detail = ai_result.error_detail or "LLM evaluation failed and fallback is disabled"
            merged_violations = ()
        elif degraded_ai:
            final_status = AnalysisStatus.PARTIAL
            error_code = None
            error_detail = ai_result.error_detail
            merged_violations = det_result.violations
        else:
            final_status = AnalysisStatus.COMPLETED
            error_code = None
            error_detail = None
            merged_violations = det_result.violations + ai_result.violations

        assessment = compute_risk(merged_violations, final_status, profile_cfg)
        finished_at = datetime.now(UTC)

        terminal_event = (
            "ANALYSIS_COMPLETED"
            if final_status == AnalysisStatus.COMPLETED
            else "ANALYSIS_PARTIAL"
            if final_status == AnalysisStatus.PARTIAL
            else "ANALYSIS_FAILED"
        )
        llm_audit_event = (
            "LLM_EVALUATION_COMPLETED"
            if ai_result.ai_coverage == AiCoverage.FULL
            else "LLM_EVALUATION_SKIPPED"
            if ai_result.ai_coverage == AiCoverage.NOT_REQUIRED
            else "LLM_EGRESS_BLOCKED"
            if ai_result.ai_coverage == AiCoverage.EGRESS_BLOCKED
            else "LLM_EVALUATION_FAILED"
        )
        staged_events = [
            "POLICY_EVALUATION_COMPLETED",
            llm_audit_event,
            "INVARIANTS_VERIFIED",
            terminal_event,
        ]
        if assessment.risk_score is not None:
            staged_events.append("SCORE_CALCULATED")

        will_update_current = (
            final_status in (AnalysisStatus.COMPLETED, AnalysisStatus.PARTIAL)
            or not prior_good
        )

        invariant_items = verify_analysis_invariants(
            FinalisationCheckInput(
                transcript=transcript,
                status=final_status,
                ai_coverage=ai_result.ai_coverage,
                assessment=assessment,
                violations=merged_violations,
                finished_at=finished_at,
                audit_event_types=staged_events,
                profile=profile_cfg,
                egress_pii_clean=ai_result.egress_pii_clean,
                prior_good_analysis_exists=prior_good,
                updating_current_analysis_pointer=will_update_current,
            )
        )
        invariant_json = [item.model_dump(mode="json") for item in invariant_items]

        _commit_finalisation(
            leased=leased,
            worker_id=worker_id,
            final_status=final_status,
            ai_result=ai_result,
            assessment=assessment,
            violations=merged_violations,
            invariant_json=invariant_json,
            finished_at=finished_at,
            error_code=error_code,
            error_detail=error_detail,
            prior_good=prior_good,
            det_count=len(det_result.violations),
            llm_audit_event=llm_audit_event,
            terminal_event=terminal_event,
        )
    except PolicyEvaluationError as exc:
        logger.warning("Policy evaluation error on job %s: %s", leased.job_id, exc.code)
        with SessionLocal() as err_session:
            with err_session.begin():
                _dead_letter_job_in_tx(
                    err_session,
                    job_id=leased.job_id,
                    call_id=leased.call_id,
                    analysis_id=leased.analysis_id,
                    error_code=exc.code,
                    error_detail=exc.message,
                    actor=worker_id,
                )
    except InvariantViolationError as exc:
        logger.error("Invariant breach prevented before commit on analysis %s: %s", leased.analysis_id, exc)
        inv_json = [item.model_dump(mode="json") for item in exc.results]
        with SessionLocal() as err_session:
            with err_session.begin():
                record_audit_event(
                    err_session,
                    event_type="INVARIANT_BREACH",
                    entity_type="analysis",
                    entity_id=leased.analysis_id,
                    call_id=leased.call_id,
                    actor=worker_id,
                    details={"invariant": exc.invariant, "detail": exc.detail},
                )
                _dead_letter_job_in_tx(
                    err_session,
                    job_id=leased.job_id,
                    call_id=leased.call_id,
                    analysis_id=leased.analysis_id,
                    error_code="INVARIANT_BREACH",
                    error_detail=exc.detail,
                    actor=worker_id,
                    invariant_results=inv_json,
                )
    except Exception as exc:
        logger.exception("Unexpected error processing job %s", leased.job_id)
        _handle_retry_or_fail(leased, worker_id=worker_id, error=exc)


def _commit_finalisation(
    *,
    leased: LeasedJob,
    worker_id: str,
    final_status: AnalysisStatus,
    ai_result: AiEvaluationResult,
    assessment: Any,
    violations: tuple[CandidateViolation, ...],
    invariant_json: list[dict[str, Any]],
    finished_at: datetime,
    error_code: str | None,
    error_detail: str | None,
    prior_good: bool,
    det_count: int,
    llm_audit_event: str,
    terminal_event: str,
) -> None:
    with SessionLocal() as session:
        with session.begin():
            job_row = session.execute(
                select(ProcessingJob)
                .where(
                    ProcessingJob.id == leased.job_id,
                    ProcessingJob.status == "LEASED",
                    ProcessingJob.locked_by == worker_id,
                )
                .with_for_update()
            ).scalar_one_or_none()
            if job_row is None:
                logger.warning("Lease lost before finalise commit for job %s", leased.job_id)
                return

            analysis_row = session.execute(
                select(CallAnalysis)
                .where(
                    CallAnalysis.id == leased.analysis_id,
                    CallAnalysis.status == AnalysisStatus.RUNNING.value,
                )
                .with_for_update()
            ).scalar_one_or_none()
            if analysis_row is None:
                logger.warning("Analysis %s is not RUNNING; aborting zombie commit", leased.analysis_id)
                return

            for v in violations:
                stmt = (
                    pg_insert(Violation)
                    .values(
                        analysis_id=leased.analysis_id,
                        call_id=leased.call_id,
                        policy_id=v.policy_id,
                        source=v.source.value,
                        category=v.category.value,
                        severity=v.severity.value,
                        confidence=v.confidence,
                        review_status=v.review_status.value,
                        description=v.description,
                        evidence_type=v.evidence_type.value,
                        evidence_turn_index=v.evidence_turn_index,
                        evidence_start=v.evidence_start,
                        evidence_end=v.evidence_end,
                        evidence_text=v.evidence_text,
                        evidence_detail=v.evidence_detail,
                    )
                    .on_conflict_do_nothing()
                )
                session.execute(stmt)

            analysis_row.status = final_status.value
            analysis_row.verdict = assessment.verdict.value
            analysis_row.risk_score = assessment.risk_score
            analysis_row.risk_level = assessment.risk_level.value if assessment.risk_level else None
            analysis_row.score_is_lower_bound = assessment.score_is_lower_bound
            analysis_row.ai_coverage = ai_result.ai_coverage.value
            analysis_row.llm_provider = ai_result.llm_provider
            analysis_row.llm_model = ai_result.llm_model
            analysis_row.llm_prompt_version = ai_result.llm_prompt_version
            analysis_row.llm_latency_ms = ai_result.llm_latency_ms
            analysis_row.invariant_results = invariant_json
            analysis_row.llm_findings = ai_result.llm_findings_meta
            analysis_row.error_code = error_code
            analysis_row.error_detail = error_detail[:1000] if error_detail else None
            analysis_row.finished_at = finished_at

            if final_status in (AnalysisStatus.COMPLETED, AnalysisStatus.PARTIAL) or not prior_good:
                session.execute(
                    update(Call)
                    .where(Call.id == leased.call_id)
                    .values(current_analysis_id=leased.analysis_id)
                )

            if final_status in (AnalysisStatus.COMPLETED, AnalysisStatus.PARTIAL):
                upsert_incident_for_analysis(
                    session,
                    call_id=leased.call_id,
                    analysis_id=leased.analysis_id,
                    verdict=assessment.verdict,
                    risk_level=assessment.risk_level,
                    violations=violations,
                    actor=worker_id,
                )

            record_audit_event(
                session,
                event_type="POLICY_EVALUATION_COMPLETED",
                entity_type="analysis",
                entity_id=leased.analysis_id,
                call_id=leased.call_id,
                actor=worker_id,
                details={"deterministic_violation_count": det_count},
            )
            record_audit_event(
                session,
                event_type=llm_audit_event,
                entity_type="analysis",
                entity_id=leased.analysis_id,
                call_id=leased.call_id,
                actor=worker_id,
                details={
                    "ai_coverage": ai_result.ai_coverage.value,
                    "llm_provider": ai_result.llm_provider,
                    "llm_model": ai_result.llm_model,
                    "llm_latency_ms": ai_result.llm_latency_ms,
                },
            )
            if assessment.risk_score is not None:
                record_audit_event(
                    session,
                    event_type="SCORE_CALCULATED",
                    entity_type="analysis",
                    entity_id=leased.analysis_id,
                    call_id=leased.call_id,
                    actor=worker_id,
                    details={
                        "verdict": assessment.verdict.value,
                        "risk_score": assessment.risk_score,
                        "risk_level": assessment.risk_level.value if assessment.risk_level else None,
                    },
                )
            record_audit_event(
                session,
                event_type="INVARIANTS_VERIFIED",
                entity_type="analysis",
                entity_id=leased.analysis_id,
                call_id=leased.call_id,
                actor=worker_id,
                details={"passed_count": len(invariant_json)},
            )
            record_audit_event(
                session,
                event_type=terminal_event,
                entity_type="analysis",
                entity_id=leased.analysis_id,
                call_id=leased.call_id,
                actor=worker_id,
                details={
                    "status": final_status.value,
                    "verdict": assessment.verdict.value,
                    "risk_score": assessment.risk_score,
                    "violation_count": len(violations),
                },
            )

            job_row.status = "SUCCEEDED"
            job_row.locked_by = None
            job_row.lease_expires_at = None
            job_row.updated_at = finished_at


def _handle_retry_or_fail(leased: LeasedJob, *, worker_id: str, error: Exception) -> None:
    err_msg = f"{type(error).__name__}: {error}"[:500]
    with SessionLocal() as session:
        with session.begin():
            job_row = session.execute(
                select(ProcessingJob)
                .where(ProcessingJob.id == leased.job_id, ProcessingJob.locked_by == worker_id)
                .with_for_update()
            ).scalar_one_or_none()
            if job_row is None:
                return
            if job_row.attempts < job_row.max_attempts:
                backoff_sec = min(30, 2 ** job_row.attempts)
                session.execute(
                    text(
                        """
                        UPDATE processing_jobs
                        SET status = 'QUEUED',
                            locked_by = NULL,
                            lease_expires_at = NULL,
                            available_at = now() + make_interval(secs => :backoff),
                            last_error = :last_error,
                            updated_at = now()
                        WHERE id = :job_id
                        """
                    ),
                    {"job_id": leased.job_id, "backoff": backoff_sec, "last_error": err_msg},
                )
                session.execute(
                    update(CallAnalysis)
                    .where(CallAnalysis.id == leased.analysis_id, CallAnalysis.status == "RUNNING")
                    .values(status="PENDING")
                )
                record_audit_event(
                    session,
                    event_type="JOB_RETRY_SCHEDULED",
                    entity_type="job",
                    entity_id=leased.job_id,
                    call_id=leased.call_id,
                    actor=worker_id,
                    details={"attempts": job_row.attempts, "backoff_sec": backoff_sec},
                )
            else:
                _dead_letter_job_in_tx(
                    session,
                    job_id=leased.job_id,
                    call_id=leased.call_id,
                    analysis_id=leased.analysis_id,
                    error_code="WORKER_EXECUTION_ERROR",
                    error_detail=err_msg,
                    actor=worker_id,
                )


async def run_worker_once(
    *,
    worker_id: str,
    settings: Settings,
    provider: LLMProvider,
) -> bool:
    """Lease and process a single job if available; return True if a job was processed."""
    leased = await asyncio.to_thread(
        lambda: _lease_with_session(worker_id=worker_id, lease_seconds=settings.JOB_LEASE_SECONDS)
    )
    if leased is None:
        return False
    await process_leased_job(leased, worker_id=worker_id, settings=settings, provider=provider)
    return True


def _lease_with_session(*, worker_id: str, lease_seconds: int) -> LeasedJob | None:
    with SessionLocal() as session:
        return lease_next_job(session, worker_id=worker_id, lease_seconds=lease_seconds)


async def drain_queue(
    *,
    settings: Settings | None = None,
    provider: LLMProvider | None = None,
    concurrency: int | None = None,
    worker_prefix: str = "worker",
) -> int:
    """Drain all currently queued jobs concurrently (used by tests and CLI helpers)."""
    cfg = settings or get_settings()
    prov = provider or build_llm_provider(cfg)
    workers = max(1, concurrency or cfg.WORKER_CONCURRENCY)
    processed_total = 0
    lock = asyncio.Lock()

    async def _loop(slot: int) -> None:
        nonlocal processed_total
        wid = f"{worker_prefix}-{os.getpid()}-{slot}"
        while True:
            did_work = await run_worker_once(worker_id=wid, settings=cfg, provider=prov)
            if not did_work:
                break
            async with lock:
                processed_total += 1

    await asyncio.gather(*(_loop(i) for i in range(workers)))
    return processed_total


async def worker_main() -> None:
    settings = get_settings()
    logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
    provider = build_llm_provider(settings)
    host_tag = f"{socket.gethostname()}-{os.getpid()}"
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    logger.info(
        "VoxGuard worker started (concurrency=%d, llm_provider=%s, llm_configured=%s)",
        settings.WORKER_CONCURRENCY,
        provider.provider_name,
        provider.is_configured,
    )

    async def _reaper_loop() -> None:
        while not stop_event.is_set():
            try:
                def _reap() -> int:
                    with SessionLocal() as s:
                        return reap_expired_leases(s, actor=f"reaper:{host_tag}")

                count = await asyncio.to_thread(_reap)
                if count > 0:
                    logger.info("Reaped %d expired job lease(s)", count)
            except Exception:
                logger.exception("Error in lease reaper loop")
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=5.0)
            except TimeoutError:
                pass

    async def _worker_slot(slot: int) -> None:
        wid = f"worker:{host_tag}:{slot}"
        while not stop_event.is_set():
            try:
                did_work = await run_worker_once(
                    worker_id=wid, settings=settings, provider=provider
                )
                if not did_work:
                    try:
                        await asyncio.wait_for(stop_event.wait(), timeout=0.25)
                    except TimeoutError:
                        pass
            except Exception:
                logger.exception("Worker slot %s encountered error", wid)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=1.0)
                except TimeoutError:
                    pass

    tasks = [asyncio.create_task(_reaper_loop())]
    for i in range(settings.WORKER_CONCURRENCY):
        tasks.append(asyncio.create_task(_worker_slot(i)))
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(worker_main())
