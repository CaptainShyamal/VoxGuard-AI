"""Policy CRUD (immutable versions), enable/disable toggle, and dry-run validator."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from voxguard.api.deps import get_request_id, require_dashboard_key
from voxguard.api.errors import ApiError
from voxguard.db.models import Policy
from voxguard.db.session import get_db
from voxguard.schemas.calls import TurnInput
from voxguard.schemas.common import PolicyCategory, RuleType, Severity
from voxguard.schemas.policies import (
    PolicyCreateRequest,
    PolicyOut,
    PolicyToggleRequest,
    PolicyValidateRequest,
    PolicyValidateResponse,
    PolicyVersionCreateRequest,
    validate_rule_definition,
)
from voxguard.services.audit import record_audit_event
from voxguard.services.pii import redact_transcript
from voxguard.services.policy_engine import PolicySpec, evaluate_deterministic_policies
from voxguard.services.preprocessing import preprocess_turns

router = APIRouter(prefix="/policies", tags=["policies"])


def _hash_policy_payload(
    *,
    policy_key: str,
    version: int,
    name: str,
    category: str,
    severity: str,
    rule_type: str,
    is_critical: bool,
    definition: dict[str, Any],
) -> str:
    canonical = json.dumps(
        {
            "policy_key": policy_key,
            "version": version,
            "name": name,
            "category": category,
            "severity": severity,
            "rule_type": rule_type,
            "is_critical": is_critical,
            "definition": definition,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _policy_to_out(p: Policy) -> PolicyOut:
    return PolicyOut(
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
        enabled=p.enabled,
        content_hash=p.content_hash,
        created_by=p.created_by,
        created_at=p.created_at,
    )


@router.get("", response_model=list[PolicyOut])
def list_policies(
    category: PolicyCategory | None = None,
    rule_type: RuleType | None = None,
    enabled: bool | None = None,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> list[PolicyOut]:
    stmt = select(Policy)
    if category is not None:
        stmt = stmt.where(Policy.category == category.value)
    if rule_type is not None:
        stmt = stmt.where(Policy.rule_type == rule_type.value)
    if enabled is not None:
        stmt = stmt.where(Policy.enabled.is_(enabled))
    stmt = stmt.order_by(Policy.policy_key.asc(), Policy.version.desc())
    rows = session.execute(stmt).scalars().all()
    return [_policy_to_out(r) for r in rows]


@router.post("/validate", response_model=PolicyValidateResponse)
def validate_policy_definition(
    payload: PolicyValidateRequest,
    _actor: str = Depends(require_dashboard_key),
) -> PolicyValidateResponse:
    try:
        normalized = validate_rule_definition(payload.rule_type, payload.definition)
    except ValueError as exc:
        raise ApiError(
            status_code=422,
            code="VALIDATION_ERROR",
            message=str(exc),
            details=[{"field": "definition", "reason": str(exc)}],
        ) from exc

    matches_out: list[dict[str, Any]] = []
    if payload.sample_turns:
        if payload.rule_type == RuleType.AI_CONTEXTUAL:
            matches_out = [{"info": "Dry-run deterministic matching skipped for AI_CONTEXTUAL policy."}]
        else:
            turns = [TurnInput.model_validate(t) for t in payload.sample_turns]
            canonical = preprocess_turns(turns)
            redacted = redact_transcript(canonical)
            spec = PolicySpec(
                id=UUID("00000000-0000-0000-0000-000000000000"),
                policy_key="DRY-RUN",
                version=1,
                name="Dry run",
                description="",
                category=payload.category,
                severity=payload.severity,
                rule_type=payload.rule_type,
                is_critical=False,
                definition=normalized,
            )
            res = evaluate_deterministic_policies(redacted, [spec])
            matches_out = [
                {
                    "description": v.description,
                    "evidence_type": v.evidence_type.value,
                    "turn_index": v.evidence_turn_index,
                    "start": v.evidence_start,
                    "end": v.evidence_end,
                    "evidence_text": v.evidence_text,
                    "evidence_detail": v.evidence_detail,
                }
                for v in res.violations
            ]

    return PolicyValidateResponse(
        valid=True,
        normalized_definition=normalized,
        dry_run_matches=matches_out,
    )


@router.get("/{policy_key}", response_model=list[PolicyOut])
def get_policy_versions(
    policy_key: str,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> list[PolicyOut]:
    rows = (
        session.execute(
            select(Policy)
            .where(Policy.policy_key == policy_key)
            .order_by(Policy.version.desc())
        )
        .scalars()
        .all()
    )
    if not rows:
        raise ApiError(status_code=404, code="POLICY_NOT_FOUND", message=f"Policy '{policy_key}' not found.")
    return [_policy_to_out(r) for r in rows]


@router.post("", response_model=PolicyOut, status_code=201)
def create_policy(
    payload: PolicyCreateRequest,
    request: Request,
    actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> PolicyOut:
    req_id = get_request_id(request)
    with session.begin():
        existing = session.execute(
            select(Policy.id).where(Policy.policy_key == payload.policy_key).limit(1)
        ).scalar_one_or_none()
        if existing is not None:
            raise ApiError(
                status_code=409,
                code="POLICY_EXISTS",
                message=f"Policy '{payload.policy_key}' already exists. Create a new version instead.",
            )

        content_hash = _hash_policy_payload(
            policy_key=payload.policy_key,
            version=1,
            name=payload.name,
            category=payload.category.value,
            severity=payload.severity.value,
            rule_type=payload.rule_type.value,
            is_critical=payload.is_critical,
            definition=payload.definition,
        )
        row = Policy(
            policy_key=payload.policy_key,
            version=1,
            name=payload.name,
            description=payload.description,
            category=payload.category.value,
            severity=payload.severity.value,
            rule_type=payload.rule_type.value,
            is_critical=payload.is_critical,
            definition=payload.definition,
            enabled=payload.enabled,
            content_hash=content_hash,
            created_by=actor,
        )
        session.add(row)
        session.flush()
        record_audit_event(
            session,
            event_type="POLICY_CREATED",
            entity_type="policy",
            entity_id=row.id,
            actor=actor,
            request_id=req_id,
            details={"policy_key": row.policy_key, "version": 1, "rule_type": row.rule_type},
        )
        return _policy_to_out(row)


@router.post("/{policy_key}/versions", response_model=PolicyOut, status_code=201)
def create_policy_version(
    policy_key: str,
    payload: PolicyVersionCreateRequest,
    request: Request,
    actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> PolicyOut:
    req_id = get_request_id(request)
    with session.begin():
        existing_rows = (
            session.execute(
                select(Policy)
                .where(Policy.policy_key == policy_key)
                .order_by(Policy.version.desc())
                .with_for_update()
            )
            .scalars()
            .all()
        )
        if not existing_rows:
            raise ApiError(
                status_code=404,
                code="POLICY_NOT_FOUND",
                message=f"Policy '{policy_key}' not found.",
            )

        next_ver = max(r.version for r in existing_rows) + 1
        if payload.enabled:
            for r in existing_rows:
                if r.enabled:
                    r.enabled = False
                    session.flush()

        content_hash = _hash_policy_payload(
            policy_key=policy_key,
            version=next_ver,
            name=payload.name,
            category=payload.category.value,
            severity=payload.severity.value,
            rule_type=payload.rule_type.value,
            is_critical=payload.is_critical,
            definition=payload.definition,
        )
        new_row = Policy(
            policy_key=policy_key,
            version=next_ver,
            name=payload.name,
            description=payload.description,
            category=payload.category.value,
            severity=payload.severity.value,
            rule_type=payload.rule_type.value,
            is_critical=payload.is_critical,
            definition=payload.definition,
            enabled=payload.enabled,
            content_hash=content_hash,
            created_by=actor,
        )
        session.add(new_row)
        session.flush()
        record_audit_event(
            session,
            event_type="POLICY_VERSION_CREATED",
            entity_type="policy",
            entity_id=new_row.id,
            actor=actor,
            request_id=req_id,
            details={"policy_key": policy_key, "version": next_ver, "enabled": payload.enabled},
        )
        return _policy_to_out(new_row)


@router.patch("/{policy_id}", response_model=PolicyOut)
def toggle_policy(
    policy_id: UUID,
    payload: PolicyToggleRequest,
    request: Request,
    actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> PolicyOut:
    req_id = get_request_id(request)
    with session.begin():
        target = session.execute(
            select(Policy).where(Policy.id == policy_id).with_for_update()
        ).scalar_one_or_none()
        if target is None:
            raise ApiError(
                status_code=404,
                code="POLICY_NOT_FOUND",
                message=f"Policy version {policy_id} not found.",
            )

        if payload.enabled and not target.enabled:
            others = (
                session.execute(
                    select(Policy)
                    .where(
                        Policy.policy_key == target.policy_key,
                        Policy.id != target.id,
                        Policy.enabled.is_(True),
                    )
                    .with_for_update()
                )
                .scalars()
                .all()
            )
            for other in others:
                other.enabled = False
                session.flush()

        target.enabled = payload.enabled
        session.flush()
        record_audit_event(
            session,
            event_type="POLICY_TOGGLED",
            entity_type="policy",
            entity_id=target.id,
            actor=actor,
            request_id=req_id,
            details={
                "policy_key": target.policy_key,
                "version": target.version,
                "enabled": payload.enabled,
            },
        )
        return _policy_to_out(target)
