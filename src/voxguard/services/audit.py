"""Transactional audit logging service (Invariant I8).

All state transitions persist immutable metadata-only audit rows in the same
database transaction as the business write. Transcript text and PII are never logged.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from voxguard.db.models import AuditLog

_FORBIDDEN_DETAIL_KEYS = frozenset(
    {
        "transcript",
        "raw_text",
        "raw_transcript",
        "api_key",
        "password",
        "secret",
        "groq_api_key",
        "database_url",
    }
)


def _sanitize_details(details: dict[str, Any] | None) -> dict[str, Any]:
    if not details:
        return {}
    clean: dict[str, Any] = {}
    for k, v in details.items():
        if k.lower() in _FORBIDDEN_DETAIL_KEYS:
            clean[k] = "[REDACTED]"
        else:
            clean[k] = v
    return clean


def record_audit_event(
    session: Session,
    *,
    event_type: str,
    entity_type: str,
    actor: str,
    entity_id: UUID | None = None,
    call_id: UUID | None = None,
    request_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Stage an immutable AuditLog entry in the active transaction."""
    row = AuditLog(
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        call_id=call_id,
        actor=actor,
        request_id=request_id,
        details=_sanitize_details(details),
    )
    session.add(row)
    return row
