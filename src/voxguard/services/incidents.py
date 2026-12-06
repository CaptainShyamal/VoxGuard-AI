"""Incident lifecycle management with atomic deduplication and append-only history."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from voxguard.db.models import Incident, IncidentEvent
from voxguard.schemas.common import SEVERITY_ORDER, IncidentStatus, RiskLevel, Severity, Verdict
from voxguard.services.audit import record_audit_event
from voxguard.services.policy_engine import CandidateViolation


class IncidentNotFoundError(RuntimeError):
    """Raised when incident id does not exist (HTTP 404)."""


class IncidentTransitionError(RuntimeError):
    """Raised on invalid incident status transition (HTTP 409)."""


class IncidentValidationError(ValueError):
    """Raised when required resolution notes or fields are missing (HTTP 422)."""


ALLOWED_TRANSITIONS: dict[IncidentStatus, frozenset[IncidentStatus]] = {
    IncidentStatus.OPEN: frozenset(
        {IncidentStatus.INVESTIGATING, IncidentStatus.RESOLVED, IncidentStatus.FALSE_POSITIVE}
    ),
    IncidentStatus.INVESTIGATING: frozenset(
        {IncidentStatus.OPEN, IncidentStatus.RESOLVED, IncidentStatus.FALSE_POSITIVE}
    ),
    IncidentStatus.RESOLVED: frozenset({IncidentStatus.OPEN}),
    IncidentStatus.FALSE_POSITIVE: frozenset({IncidentStatus.OPEN}),
}


def _max_violation_severity(violations: Sequence[CandidateViolation], risk_level: RiskLevel | None) -> Severity:
    if not violations:
        return Severity.CRITICAL if risk_level == RiskLevel.CRITICAL else Severity.HIGH
    return max((v.severity for v in violations), key=lambda s: SEVERITY_ORDER[s])


def upsert_incident_for_analysis(
    session: Session,
    *,
    call_id: UUID,
    analysis_id: UUID,
    verdict: Verdict,
    risk_level: RiskLevel | None,
    violations: Sequence[CandidateViolation],
    actor: str = "worker",
    request_id: str | None = None,
) -> tuple[UUID, str] | None:
    """Create or link the single incident for a HIGH/CRITICAL NON_COMPLIANT call.

    Never overwrites operator-managed `status`, `assignee`, or `resolution_notes` (Invariant I9).
    Returns (incident_id, audit_event_type) if an incident was upserted, else None.
    """
    if verdict != Verdict.NON_COMPLIANT or risk_level not in (RiskLevel.HIGH, RiskLevel.CRITICAL):
        return None

    sev = _max_violation_severity(violations, risk_level)
    row = session.execute(
        text(
            """
            INSERT INTO incidents (call_id, first_analysis_id, latest_analysis_id, severity, status)
            VALUES (:call_id, :analysis_id, :analysis_id, CAST(:severity AS severity), 'OPEN')
            ON CONFLICT (call_id) DO UPDATE
                SET latest_analysis_id = EXCLUDED.latest_analysis_id,
                    severity = EXCLUDED.severity,
                    updated_at = now()
            RETURNING id, (xmax = 0) AS created
            """
        ),
        {
            "call_id": call_id,
            "analysis_id": analysis_id,
            "severity": sev.value,
        },
    ).one()

    incident_id = UUID(str(row[0]))
    created = bool(row[1])
    event_type = "CREATED" if created else "LINKED_ANALYSIS"
    audit_event = "INCIDENT_CREATED" if created else "INCIDENT_UPDATED"

    session.add(
        IncidentEvent(
            incident_id=incident_id,
            event_type=event_type,
            from_status=None,
            to_status=IncidentStatus.OPEN.value if created else None,
            note=f"Linked analysis {analysis_id} ({risk_level.value})",
            actor=actor,
        )
    )
    record_audit_event(
        session,
        event_type=audit_event,
        entity_type="incident",
        entity_id=incident_id,
        call_id=call_id,
        actor=actor,
        request_id=request_id,
        details={"analysis_id": str(analysis_id), "severity": sev.value, "created": created},
    )
    return incident_id, audit_event


def add_incident_note(
    session: Session,
    *,
    incident_id: UUID,
    note: str,
    actor: str,
    request_id: str | None = None,
) -> IncidentEvent:
    """Append an operator note to an incident in one transaction."""
    clean_note = note.strip()
    if not clean_note:
        raise IncidentValidationError("Note text cannot be empty.")

    with session.begin():
        incident = session.execute(
            select(Incident).where(Incident.id == incident_id).with_for_update()
        ).scalar_one_or_none()
        if incident is None:
            raise IncidentNotFoundError(f"Incident {incident_id} not found")

        now = datetime.now(UTC)
        incident.updated_at = now
        ev = IncidentEvent(
            incident_id=incident.id,
            event_type="NOTE_ADDED",
            note=clean_note,
            actor=actor,
        )
        session.add(ev)
        session.flush()
        record_audit_event(
            session,
            event_type="INCIDENT_UPDATED",
            entity_type="incident",
            entity_id=incident.id,
            call_id=incident.call_id,
            actor=actor,
            request_id=request_id,
            details={"event_type": "NOTE_ADDED", "event_id": ev.id},
        )
        return ev


def update_incident(
    session: Session,
    *,
    incident_id: UUID,
    new_status: IncidentStatus | None,
    assignee: str | None,
    resolution_notes: str | None,
    actor: str,
    request_id: str | None = None,
) -> Incident:
    """Update incident status/assignee/resolution with strict state transition checks."""
    with session.begin():
        incident = session.execute(
            select(Incident).where(Incident.id == incident_id).with_for_update()
        ).scalar_one_or_none()
        if incident is None:
            raise IncidentNotFoundError(f"Incident {incident_id} not found")

        now = datetime.now(UTC)
        current_status = IncidentStatus(incident.status)

        if assignee is not None and assignee != incident.assignee:
            clean_assignee = assignee.strip() or None
            incident.assignee = clean_assignee
            session.add(
                IncidentEvent(
                    incident_id=incident.id,
                    event_type="ASSIGNED",
                    note=f"Assigned to {clean_assignee or 'unassigned'}",
                    actor=actor,
                )
            )

        if resolution_notes is not None:
            incident.resolution_notes = resolution_notes.strip() or None

        if new_status is not None and new_status != current_status:
            allowed = ALLOWED_TRANSITIONS.get(current_status, frozenset())
            if new_status not in allowed:
                raise IncidentTransitionError(
                    f"Cannot transition incident from {current_status.value} to {new_status.value}"
                )
            if new_status in (IncidentStatus.RESOLVED, IncidentStatus.FALSE_POSITIVE):
                effective_notes = (incident.resolution_notes or "").strip()
                if not effective_notes:
                    raise IncidentValidationError(
                        f"resolution_notes is required when setting status to {new_status.value}"
                    )
                incident.resolved_at = now
            elif new_status == IncidentStatus.OPEN:
                incident.resolved_at = None

            incident.status = new_status.value
            session.add(
                IncidentEvent(
                    incident_id=incident.id,
                    event_type="STATUS_CHANGED",
                    from_status=current_status.value,
                    to_status=new_status.value,
                    note=incident.resolution_notes,
                    actor=actor,
                )
            )
            record_audit_event(
                session,
                event_type="INCIDENT_STATUS_CHANGED",
                entity_type="incident",
                entity_id=incident.id,
                call_id=incident.call_id,
                actor=actor,
                request_id=request_id,
                details={"from_status": current_status.value, "to_status": new_status.value},
            )
        else:
            record_audit_event(
                session,
                event_type="INCIDENT_UPDATED",
                entity_type="incident",
                entity_id=incident.id,
                call_id=incident.call_id,
                actor=actor,
                request_id=request_id,
                details={"status": incident.status, "assignee": incident.assignee},
            )

        incident.updated_at = now
        return incident
