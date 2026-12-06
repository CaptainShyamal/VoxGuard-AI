"""Incident management endpoints with append-only history events."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from voxguard.api.deps import get_request_id, require_dashboard_key
from voxguard.api.errors import ApiError
from voxguard.db.models import Call, Incident, IncidentEvent
from voxguard.db.session import get_db
from voxguard.schemas.common import IncidentStatus, Severity
from voxguard.schemas.incidents import (
    IncidentDetailResponse,
    IncidentEventOut,
    IncidentListResponse,
    IncidentNoteRequest,
    IncidentOut,
    IncidentPatchRequest,
)
from voxguard.services.incidents import (
    IncidentNotFoundError,
    IncidentTransitionError,
    IncidentValidationError,
    add_incident_note,
    update_incident,
)

router = APIRouter(prefix="/incidents", tags=["incidents"])


def _event_to_out(ev: IncidentEvent) -> IncidentEventOut:
    return IncidentEventOut(
        id=ev.id,
        incident_id=ev.incident_id,
        event_type=ev.event_type,
        from_status=IncidentStatus(ev.from_status) if ev.from_status else None,
        to_status=IncidentStatus(ev.to_status) if ev.to_status else None,
        note=ev.note,
        actor=ev.actor,
        created_at=ev.created_at,
    )


@router.get("", response_model=IncidentListResponse)
def list_incidents(
    status: IncidentStatus | None = None,
    severity: Severity | None = None,
    assignee: str | None = None,
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    is_demo: bool | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> IncidentListResponse:
    clauses = ["1=1"]
    params: dict[str, Any] = {"limit": limit}
    if status is not None:
        clauses.append("i.status = CAST(:status AS incident_status)")
        params["status"] = status.value
    if severity is not None:
        clauses.append("i.severity = CAST(:severity AS severity)")
        params["severity"] = severity.value
    if assignee:
        clauses.append("i.assignee = :assignee")
        params["assignee"] = assignee
    if from_ts is not None:
        clauses.append("i.opened_at >= :from_ts")
        params["from_ts"] = from_ts
    if to_ts is not None:
        clauses.append("i.opened_at <= :to_ts")
        params["to_ts"] = to_ts
    if is_demo is not None:
        clauses.append("c.is_demo = :is_demo")
        params["is_demo"] = is_demo

    where_sql = " AND ".join(clauses)
    rows = session.execute(
        text(
            f"""
            SELECT
                i.id, i.call_id, c.external_call_id, c.agent_id, c.is_demo,
                i.first_analysis_id, i.latest_analysis_id, i.severity, i.status,
                i.assignee, i.resolution_notes, i.opened_at, i.updated_at, i.resolved_at
            FROM incidents i
            JOIN calls c ON c.id = i.call_id
            WHERE {where_sql}
            ORDER BY i.opened_at DESC, i.id DESC
            LIMIT :limit
            """
        ),
        params,
    ).mappings().all()

    return IncidentListResponse(
        items=[
            IncidentOut(
                id=UUID(str(r["id"])),
                call_id=UUID(str(r["call_id"])),
                external_call_id=r["external_call_id"],
                agent_id=r["agent_id"],
                is_demo=bool(r["is_demo"]),
                first_analysis_id=UUID(str(r["first_analysis_id"])),
                latest_analysis_id=UUID(str(r["latest_analysis_id"])),
                severity=Severity(r["severity"]),
                status=IncidentStatus(r["status"]),
                assignee=r["assignee"],
                resolution_notes=r["resolution_notes"],
                opened_at=r["opened_at"],
                updated_at=r["updated_at"],
                resolved_at=r["resolved_at"],
            )
            for r in rows
        ]
    )


@router.get("/{incident_id}", response_model=IncidentDetailResponse)
def get_incident_detail(
    incident_id: UUID,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> IncidentDetailResponse:
    row = session.execute(
        select(Incident, Call.external_call_id, Call.agent_id, Call.is_demo)
        .join(Call, Call.id == Incident.call_id)
        .where(Incident.id == incident_id)
    ).first()
    if row is None:
        raise ApiError(status_code=404, code="INCIDENT_NOT_FOUND", message=f"Incident {incident_id} not found.")

    inc, ext_id, agent_id, is_demo = row
    events = (
        session.execute(
            select(IncidentEvent)
            .where(IncidentEvent.incident_id == incident_id)
            .order_by(IncidentEvent.id.asc())
        )
        .scalars()
        .all()
    )

    return IncidentDetailResponse(
        incident=IncidentOut(
            id=inc.id,
            call_id=inc.call_id,
            external_call_id=ext_id,
            agent_id=agent_id,
            is_demo=bool(is_demo),
            first_analysis_id=inc.first_analysis_id,
            latest_analysis_id=inc.latest_analysis_id,
            severity=Severity(inc.severity),
            status=IncidentStatus(inc.status),
            assignee=inc.assignee,
            resolution_notes=inc.resolution_notes,
            opened_at=inc.opened_at,
            updated_at=inc.updated_at,
            resolved_at=inc.resolved_at,
        ),
        events=[_event_to_out(ev) for ev in events],
    )


@router.post("/{incident_id}/notes", response_model=IncidentEventOut, status_code=201)
def post_incident_note(
    incident_id: UUID,
    payload: IncidentNoteRequest,
    request: Request,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> IncidentEventOut:
    req_id = get_request_id(request)
    try:
        ev = add_incident_note(
            session,
            incident_id=incident_id,
            note=payload.note,
            actor=payload.actor,
            request_id=req_id,
        )
    except IncidentNotFoundError as exc:
        raise ApiError(status_code=404, code="INCIDENT_NOT_FOUND", message=str(exc)) from exc
    except IncidentValidationError as exc:
        raise ApiError(status_code=422, code="VALIDATION_ERROR", message=str(exc)) from exc
    return _event_to_out(ev)


@router.patch("/{incident_id}", response_model=IncidentDetailResponse)
def patch_incident(
    incident_id: UUID,
    payload: IncidentPatchRequest,
    request: Request,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> IncidentDetailResponse:
    req_id = get_request_id(request)
    try:
        update_incident(
            session,
            incident_id=incident_id,
            new_status=payload.status,
            assignee=payload.assignee,
            resolution_notes=payload.resolution_notes,
            actor=payload.actor,
            request_id=req_id,
        )
    except IncidentNotFoundError as exc:
        raise ApiError(status_code=404, code="INCIDENT_NOT_FOUND", message=str(exc)) from exc
    except IncidentTransitionError as exc:
        raise ApiError(status_code=409, code="INVALID_TRANSITION", message=str(exc)) from exc
    except IncidentValidationError as exc:
        raise ApiError(status_code=422, code="VALIDATION_ERROR", message=str(exc)) from exc

    return get_incident_detail(incident_id, _actor=_actor, session=session)
