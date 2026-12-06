"""Idempotent call ingestion and reprocess scheduling (Invariants I1, I6, I9, I10)."""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from voxguard.config import Settings
from voxguard.db.models import Call, CallAnalysis, Policy, ProcessingJob, ScoringProfile
from voxguard.schemas.calls import CallSubmitRequest
from voxguard.schemas.common import AiCoverage, AnalysisStatus
from voxguard.services.audit import record_audit_event
from voxguard.services.pii import RedactedTranscript, redact_customer_ref, redact_transcript
from voxguard.services.preprocessing import (
    PayloadTooLargeError,
    PreprocessingError,
    preprocess_turns,
    validate_started_at,
)


class CallConflictError(RuntimeError):
    """Raised on same (source_system, external_call_id) with different content_hash (HTTP 409)."""

    def __init__(self, message: str, *, existing_call_id: UUID) -> None:
        super().__init__(message)
        self.message = message
        self.existing_call_id = existing_call_id


class ReprocessConflictError(RuntimeError):
    """Raised when a non-terminal analysis already exists for the call (HTTP 409)."""

    def __init__(self, message: str, *, code: str = "REPROCESS_IN_PROGRESS") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class CallNotFoundError(RuntimeError):
    """Raised when call_id does not exist (HTTP 404)."""


class SystemNotSeededError(RuntimeError):
    """Raised when active scoring profile is missing (HTTP 503)."""


@dataclass(frozen=True)
class IngestResult:
    call_id: UUID
    analysis_id: UUID
    status: AnalysisStatus
    duplicate: bool


@dataclass(frozen=True)
class ReprocessResult:
    call_id: UUID
    analysis_id: UUID
    analysis_version: int
    status: AnalysisStatus


def compute_hmac_content_hash(
    *,
    source_system: str,
    external_call_id: str,
    agent_id: str,
    customer_ref: str | None,
    started_at_iso: str,
    duration_seconds: int | None,
    redacted: RedactedTranscript,
    secret: str,
) -> str:
    """Compute HMAC-SHA256 over the canonical redacted payload (ADR-05)."""
    payload = {
        "source_system": source_system,
        "external_call_id": external_call_id,
        "agent_id": agent_id,
        "customer_ref": customer_ref,
        "started_at": started_at_iso,
        "duration_seconds": duration_seconds,
        "turns": [
            {"idx": t.idx, "speaker": t.speaker, "text": t.text, "offset_seconds": t.offset_seconds}
            for t in redacted.turns
        ],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def _load_active_policy_snapshot(session: Session) -> tuple[ScoringProfile, list[dict[str, Any]], str]:
    profile = session.execute(
        select(ScoringProfile).where(ScoringProfile.is_active.is_(True)).limit(1)
    ).scalar_one_or_none()
    if profile is None:
        raise SystemNotSeededError("No active scoring profile found; run policy seed first.")

    policies = (
        session.execute(
            select(Policy)
            .where(Policy.enabled.is_(True))
            .order_by(Policy.policy_key.asc(), Policy.version.desc())
        )
        .scalars()
        .all()
    )
    snapshot = [
        {
            "policy_id": str(p.id),
            "policy_key": p.policy_key,
            "version": p.version,
            "rule_type": str(p.rule_type),
        }
        for p in policies
    ]
    policy_set_hash = hashlib.sha256(
        json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return profile, snapshot, policy_set_hash


def ingest_call(
    session: Session,
    request: CallSubmitRequest,
    *,
    settings: Settings,
    actor: str = "api:ingest",
    request_id: str | None = None,
) -> IngestResult:
    """Validate, redact PII, and idempotently persist a call + initial analysis + job."""
    try:
        started_at_utc = validate_started_at(request.started_at)
        canonical = preprocess_turns(
            request.turns,
            max_turns=settings.MAX_TRANSCRIPT_TURNS,
            max_chars=settings.MAX_TRANSCRIPT_CHARS,
        )
    except (PreprocessingError, PayloadTooLargeError) as exc:
        try:
            with session.begin():
                record_audit_event(
                    session,
                    event_type="INGEST_REJECTED",
                    entity_type="call",
                    actor=actor,
                    request_id=request_id,
                    details={
                        "source_system": request.source_system,
                        "external_call_id": request.external_call_id,
                        "reason": exc.message,
                        "field": exc.field,
                    },
                )
        except Exception:
            session.rollback()
        raise

    redacted = redact_transcript(canonical)
    safe_customer_ref = redact_customer_ref(request.customer_ref)
    content_hash = compute_hmac_content_hash(
        source_system=request.source_system.strip(),
        external_call_id=request.external_call_id.strip(),
        agent_id=request.agent_id.strip(),
        customer_ref=safe_customer_ref,
        started_at_iso=started_at_utc.isoformat(),
        duration_seconds=request.duration_seconds,
        redacted=redacted,
        secret=settings.HMAC_SECRET.get_secret_value(),
    )

    transcript_json = [
        {
            "idx": t.idx,
            "speaker": t.speaker,
            "text": t.text,
            "offset_seconds": t.offset_seconds,
        }
        for t in redacted.turns
    ]
    pii_summary_json = redacted.pii_summary.to_dict()

    with session.begin():
        profile, policy_snapshot, policy_set_hash = _load_active_policy_snapshot(session)

        insert_stmt = (
            pg_insert(Call)
            .values(
                source_system=request.source_system.strip(),
                external_call_id=request.external_call_id.strip(),
                content_hash=content_hash,
                agent_id=request.agent_id.strip(),
                customer_ref=safe_customer_ref,
                is_demo=request.is_demo,
                started_at=started_at_utc,
                duration_seconds=request.duration_seconds,
                turn_count=len(redacted.turns),
                transcript=transcript_json,
                pii_summary=pii_summary_json,
            )
            .on_conflict_do_nothing(index_elements=["source_system", "external_call_id"])
            .returning(Call.id)
        )
        inserted_call_id = session.execute(insert_stmt).scalar_one_or_none()

        if inserted_call_id is None:
            existing = session.execute(
                select(Call).where(
                    Call.source_system == request.source_system.strip(),
                    Call.external_call_id == request.external_call_id.strip(),
                )
            ).scalar_one()

            if not hmac.compare_digest(existing.content_hash, content_hash):
                record_audit_event(
                    session,
                    event_type="INGEST_CONFLICT",
                    entity_type="call",
                    entity_id=existing.id,
                    call_id=existing.id,
                    actor=actor,
                    request_id=request_id,
                    details={
                        "source_system": existing.source_system,
                        "external_call_id": existing.external_call_id,
                        "existing_hash": existing.content_hash[:12],
                        "incoming_hash": content_hash[:12],
                    },
                )
                raise CallConflictError(
                    "Call already exists with different content hash.",
                    existing_call_id=existing.id,
                )

            latest_analysis = session.execute(
                select(CallAnalysis)
                .where(CallAnalysis.call_id == existing.id)
                .order_by(CallAnalysis.analysis_version.desc())
                .limit(1)
            ).scalar_one()

            record_audit_event(
                session,
                event_type="DUPLICATE_SUBMISSION",
                entity_type="call",
                entity_id=existing.id,
                call_id=existing.id,
                actor=actor,
                request_id=request_id,
                details={
                    "source_system": existing.source_system,
                    "external_call_id": existing.external_call_id,
                    "analysis_id": str(latest_analysis.id),
                },
            )
            return IngestResult(
                call_id=existing.id,
                analysis_id=latest_analysis.id,
                status=AnalysisStatus(latest_analysis.status),
                duplicate=True,
            )

        analysis = CallAnalysis(
            call_id=inserted_call_id,
            analysis_version=1,
            trigger="INGEST",
            status=AnalysisStatus.PENDING.value,
            ai_coverage=AiCoverage.NOT_REQUIRED.value,
            scoring_profile_id=profile.id,
            policy_snapshot=policy_snapshot,
            policy_set_hash=policy_set_hash,
            requested_by=actor,
        )
        session.add(analysis)
        session.flush()

        session.execute(
            update(Call)
            .where(Call.id == inserted_call_id)
            .values(current_analysis_id=analysis.id)
        )

        job = ProcessingJob(
            call_id=inserted_call_id,
            analysis_id=analysis.id,
            status="QUEUED",
            attempts=0,
            max_attempts=settings.JOB_MAX_ATTEMPTS,
        )
        session.add(job)

        record_audit_event(
            session,
            event_type="CALL_RECEIVED",
            entity_type="call",
            entity_id=inserted_call_id,
            call_id=inserted_call_id,
            actor=actor,
            request_id=request_id,
            details={
                "source_system": request.source_system.strip(),
                "external_call_id": request.external_call_id.strip(),
                "turn_count": len(redacted.turns),
            },
        )
        record_audit_event(
            session,
            event_type="CALL_VALIDATED",
            entity_type="call",
            entity_id=inserted_call_id,
            call_id=inserted_call_id,
            actor=actor,
            request_id=request_id,
            details={
                "pii_total_redactions": redacted.pii_summary.total_redactions,
                "pii_counts": redacted.pii_summary.counts,
                "content_hash": content_hash[:16],
            },
        )
        record_audit_event(
            session,
            event_type="CALL_INGESTED",
            entity_type="call",
            entity_id=inserted_call_id,
            call_id=inserted_call_id,
            actor=actor,
            request_id=request_id,
            details={
                "analysis_id": str(analysis.id),
                "analysis_version": 1,
                "is_demo": request.is_demo,
            },
        )

        return IngestResult(
            call_id=inserted_call_id,
            analysis_id=analysis.id,
            status=AnalysisStatus.PENDING,
            duplicate=False,
        )


def request_reprocess(
    session: Session,
    *,
    call_id: UUID,
    reason: str,
    settings: Settings,
    actor: str = "operator",
    request_id: str | None = None,
) -> ReprocessResult:
    """Queue a new immutable analysis version for an existing call (Invariant I9)."""
    with session.begin():
        call_row = session.execute(
            select(Call).where(Call.id == call_id).with_for_update()
        ).scalar_one_or_none()
        if call_row is None:
            raise CallNotFoundError(f"Call {call_id} not found")

        in_progress = session.execute(
            select(CallAnalysis.id)
            .where(
                CallAnalysis.call_id == call_id,
                CallAnalysis.status.in_([AnalysisStatus.PENDING.value, AnalysisStatus.RUNNING.value]),
            )
            .limit(1)
        ).scalar_one_or_none()
        if in_progress is not None:
            raise ReprocessConflictError(
                "A reprocess or analysis is already PENDING or RUNNING for this call."
            )

        max_ver = session.execute(
            select(func.coalesce(func.max(CallAnalysis.analysis_version), 0)).where(
                CallAnalysis.call_id == call_id
            )
        ).scalar_one()
        next_ver = int(max_ver) + 1

        profile, policy_snapshot, policy_set_hash = _load_active_policy_snapshot(session)
        analysis = CallAnalysis(
            call_id=call_id,
            analysis_version=next_ver,
            trigger="REPROCESS",
            status=AnalysisStatus.PENDING.value,
            ai_coverage=AiCoverage.NOT_REQUIRED.value,
            scoring_profile_id=profile.id,
            policy_snapshot=policy_snapshot,
            policy_set_hash=policy_set_hash,
            requested_by=actor,
        )
        session.add(analysis)
        session.flush()

        job = ProcessingJob(
            call_id=call_id,
            analysis_id=analysis.id,
            status="QUEUED",
            attempts=0,
            max_attempts=settings.JOB_MAX_ATTEMPTS,
        )
        session.add(job)

        record_audit_event(
            session,
            event_type="REPROCESS_REQUESTED",
            entity_type="analysis",
            entity_id=analysis.id,
            call_id=call_id,
            actor=actor,
            request_id=request_id,
            details={"analysis_version": next_ver, "reason": reason},
        )

        return ReprocessResult(
            call_id=call_id,
            analysis_id=analysis.id,
            analysis_version=next_ver,
            status=AnalysisStatus.PENDING,
        )
