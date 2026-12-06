"""Schemas for incidents and append-only incident history events."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from voxguard.schemas.common import IncidentStatus, Severity


class IncidentEventOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    incident_id: UUID
    event_type: str
    from_status: IncidentStatus | None = None
    to_status: IncidentStatus | None = None
    note: str | None = None
    actor: str
    created_at: datetime


class IncidentOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    call_id: UUID
    external_call_id: str | None = None
    agent_id: str | None = None
    is_demo: bool = False
    first_analysis_id: UUID
    latest_analysis_id: UUID
    severity: Severity
    status: IncidentStatus
    assignee: str | None = None
    resolution_notes: str | None = None
    opened_at: datetime
    updated_at: datetime
    resolved_at: datetime | None = None


class IncidentDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incident: IncidentOut
    events: list[IncidentEventOut]


class IncidentListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[IncidentOut]


class IncidentNoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(min_length=1, max_length=2000)
    actor: str = Field(default="operator", min_length=1, max_length=128)


class IncidentPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: IncidentStatus | None = None
    assignee: str | None = Field(default=None, max_length=128)
    resolution_notes: str | None = Field(default=None, max_length=2000)
    actor: str = Field(default="operator", min_length=1, max_length=128)

    @model_validator(mode="after")
    def _check_not_empty(self) -> IncidentPatchRequest:
        if self.status is None and self.assignee is None and self.resolution_notes is None:
            raise ValueError("At least one field (status, assignee, resolution_notes) must be provided")
        return self
