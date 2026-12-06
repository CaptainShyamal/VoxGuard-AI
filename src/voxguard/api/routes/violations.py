"""Violations query route with keyset pagination."""

from __future__ import annotations

import base64
import json
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from voxguard.api.deps import require_dashboard_key
from voxguard.api.errors import ApiError
from voxguard.db.session import get_db
from voxguard.schemas.calls import ViolationListResponse, ViolationOut
from voxguard.schemas.common import (
    EvidenceType,
    PolicyCategory,
    ReviewStatus,
    Severity,
    ViolationSource,
)

router = APIRouter(prefix="/violations", tags=["violations"])


@router.get("", response_model=ViolationListResponse)
def list_violations(
    policy_key: str | None = None,
    category: PolicyCategory | None = None,
    severity: Severity | None = None,
    source: ViolationSource | None = None,
    review_status: ReviewStatus | None = None,
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    is_demo: bool | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> ViolationListResponse:
    clauses = ["1=1"]
    params: dict[str, Any] = {"limit": limit + 1}

    if policy_key:
        clauses.append("p.policy_key = :policy_key")
        params["policy_key"] = policy_key
    if category is not None:
        clauses.append("v.category = :category")
        params["category"] = category.value
    if severity is not None:
        clauses.append("v.severity = CAST(:severity AS severity)")
        params["severity"] = severity.value
    if source is not None:
        clauses.append("v.source = :source")
        params["source"] = source.value
    if review_status is not None:
        clauses.append("v.review_status = :review_status")
        params["review_status"] = review_status.value
    if from_ts is not None:
        clauses.append("v.created_at >= :from_ts")
        params["from_ts"] = from_ts
    if to_ts is not None:
        clauses.append("v.created_at <= :to_ts")
        params["to_ts"] = to_ts
    if is_demo is not None:
        clauses.append("c.is_demo = :is_demo")
        params["is_demo"] = is_demo

    if cursor:
        try:
            decoded = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8"))
            params["cur_created"] = datetime.fromisoformat(str(decoded["created_at"]))
            params["cur_id"] = UUID(str(decoded["id"]))
        except Exception as exc:
            raise ApiError(status_code=422, code="INVALID_CURSOR", message="Invalid pagination cursor.") from exc
        clauses.append("(v.created_at, v.id) < (:cur_created, :cur_id)")

    where_sql = " AND ".join(clauses)
    rows = session.execute(
        text(
            f"""
            SELECT
                v.id, v.analysis_id, v.call_id, v.policy_id,
                p.policy_key, p.name AS policy_name,
                v.source, v.category, v.severity, v.confidence,
                v.review_status, v.description,
                v.evidence_type, v.evidence_turn_index,
                v.evidence_start, v.evidence_end, v.evidence_text, v.evidence_detail,
                v.created_at
            FROM violations v
            JOIN policies p ON p.id = v.policy_id
            JOIN calls c ON c.id = v.call_id
            WHERE {where_sql}
            ORDER BY v.created_at DESC, v.id DESC
            LIMIT :limit
            """
        ),
        params,
    ).mappings().all()

    has_more = len(rows) > limit
    page_rows = rows[:limit]
    items = [
        ViolationOut(
            id=UUID(str(r["id"])),
            analysis_id=UUID(str(r["analysis_id"])),
            call_id=UUID(str(r["call_id"])),
            policy_id=UUID(str(r["policy_id"])),
            policy_key=r["policy_key"],
            policy_name=r["policy_name"],
            source=ViolationSource(r["source"]),
            category=PolicyCategory(r["category"]),
            severity=Severity(r["severity"]),
            confidence=Decimal(str(r["confidence"])),
            review_status=ReviewStatus(r["review_status"]),
            description=r["description"],
            evidence_type=EvidenceType(r["evidence_type"]),
            evidence_turn_index=r["evidence_turn_index"],
            evidence_start=r["evidence_start"],
            evidence_end=r["evidence_end"],
            evidence_text=r["evidence_text"],
            evidence_detail=r["evidence_detail"],
            created_at=r["created_at"],
        )
        for r in page_rows
    ]

    next_cursor: str | None = None
    if has_more and items:
        last = items[-1]
        raw = json.dumps({"created_at": last.created_at.isoformat(), "id": str(last.id)}).encode("utf-8")
        next_cursor = base64.urlsafe_b64encode(raw).decode("ascii")

    return ViolationListResponse(items=items, next_cursor=next_cursor)
