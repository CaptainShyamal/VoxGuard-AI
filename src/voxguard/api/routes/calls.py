"""Call ingestion, query, detail, analysis history, and reprocess routes."""

from __future__ import annotations

import base64
import json
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from voxguard.api.deps import get_request_id, require_dashboard_key, require_ingest_key
from voxguard.api.errors import ApiError
from voxguard.config import Settings, get_settings
from voxguard.db.models import Call, CallAnalysis, Incident, ScoringProfile
from voxguard.db.session import SessionLocal, get_db
from voxguard.schemas.calls import (
    AnalysisOut,
    BatchCallItemResult,
    BatchCallSubmitRequest,
    BatchCallSubmitResponse,
    CallAnalysesResponse,
    CallDetailResponse,
    CallListResponse,
    CallSubmitRequest,
    CallSubmitResponse,
    CallSummaryItem,
    InvariantResultItem,
    PiiSummaryOut,
    RedactedTurnOut,
    ReprocessRequest,
    ReprocessResponse,
    ScoreBreakdownItem,
    ViolationOut,
)
from voxguard.schemas.common import (
    AiCoverage,
    AnalysisStatus,
    EvidenceType,
    PolicyCategory,
    ReviewStatus,
    RiskLevel,
    Severity,
    Verdict,
    ViolationSource,
    derive_ai_evaluation_status,
)
from voxguard.services.ingestion import (
    CallConflictError,
    CallNotFoundError,
    ReprocessConflictError,
    SystemNotSeededError,
    ingest_call,
    request_reprocess,
)
from voxguard.services.preprocessing import PayloadTooLargeError, PreprocessingError
from voxguard.services.risk import DEFAULT_CATEGORY_WEIGHTS, DEFAULT_SEVERITY_VALUES

router = APIRouter(prefix="/calls", tags=["calls"])


def _encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_cursor(cursor: str) -> dict[str, Any]:
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii"))
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("cursor must be a JSON object")
        return parsed
    except Exception as exc:
        raise ApiError(
            status_code=422,
            code="INVALID_CURSOR",
            message="Pagination cursor is invalid.",
        ) from exc


def _analysis_to_out(a: CallAnalysis) -> AnalysisOut:
    cov = AiCoverage(a.ai_coverage)
    inv_items: list[InvariantResultItem] | None = None
    if a.invariant_results is not None:
        inv_items = [InvariantResultItem.model_validate(item) for item in a.invariant_results]
    return AnalysisOut(
        id=a.id,
        call_id=a.call_id,
        analysis_version=a.analysis_version,
        trigger=a.trigger,
        status=AnalysisStatus(a.status),
        verdict=Verdict(a.verdict) if a.verdict else None,
        risk_score=a.risk_score,
        risk_level=RiskLevel(a.risk_level) if a.risk_level else None,
        score_is_lower_bound=a.score_is_lower_bound,
        ai_coverage=cov,
        ai_evaluation_status=derive_ai_evaluation_status(cov),
        scoring_profile_id=a.scoring_profile_id,
        policy_snapshot=a.policy_snapshot or [],
        policy_set_hash=a.policy_set_hash,
        llm_provider=a.llm_provider,
        llm_model=a.llm_model,
        llm_prompt_version=a.llm_prompt_version,
        llm_latency_ms=a.llm_latency_ms,
        invariant_results=inv_items,
        llm_findings=a.llm_findings,
        error_code=a.error_code,
        error_detail=a.error_detail,
        requested_by=a.requested_by,
        created_at=a.created_at,
        started_at=a.started_at,
        finished_at=a.finished_at,
    )


@router.post("", response_model=CallSubmitResponse)
def submit_call(
    payload: CallSubmitRequest,
    request: Request,
    response: Response,
    actor: str = Depends(require_ingest_key),
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> CallSubmitResponse:
    req_id = get_request_id(request)
    try:
        res = ingest_call(session, payload, settings=settings, actor=actor, request_id=req_id)
    except PayloadTooLargeError as exc:
        raise ApiError(
            status_code=413,
            code="PAYLOAD_TOO_LARGE",
            message=exc.message,
            details=[{"field": exc.field, "reason": exc.message}] if exc.field else [],
        ) from exc
    except PreprocessingError as exc:
        raise ApiError(
            status_code=422,
            code="VALIDATION_ERROR",
            message=exc.message,
            details=[{"field": exc.field, "reason": exc.message}] if exc.field else [],
        ) from exc
    except CallConflictError as exc:
        raise ApiError(
            status_code=409,
            code="CALL_CONFLICT",
            message=exc.message,
            details=[{"existing_call_id": str(exc.existing_call_id)}],
        ) from exc
    except SystemNotSeededError as exc:
        raise ApiError(
            status_code=503,
            code="SYSTEM_NOT_SEEDED",
            message=str(exc),
        ) from exc

    response.status_code = 200 if res.duplicate else 202
    return CallSubmitResponse(
        call_id=res.call_id,
        analysis_id=res.analysis_id,
        status=res.status,
        duplicate=res.duplicate,
    )


@router.post("/batch", response_model=BatchCallSubmitResponse)
def submit_calls_batch(
    payload: BatchCallSubmitRequest,
    request: Request,
    actor: str = Depends(require_ingest_key),
    settings: Settings = Depends(get_settings),
) -> BatchCallSubmitResponse:
    req_id = get_request_id(request)
    results: list[BatchCallItemResult] = []

    for idx, raw_item in enumerate(payload.items):
        try:
            call_req = CallSubmitRequest.model_validate(raw_item)
        except ValidationError as exc:
            results.append(
                BatchCallItemResult(
                    index=idx,
                    status=422,
                    error={"code": "VALIDATION_ERROR", "message": "Invalid call item", "details": exc.errors()},
                )
            )
            continue

        with SessionLocal() as item_session:
            try:
                res = ingest_call(
                    item_session, call_req, settings=settings, actor=actor, request_id=req_id
                )
                results.append(
                    BatchCallItemResult(
                        index=idx,
                        status=200 if res.duplicate else 202,
                        call_id=res.call_id,
                        analysis_id=res.analysis_id,
                        duplicate=res.duplicate,
                    )
                )
            except PayloadTooLargeError as exc:
                results.append(
                    BatchCallItemResult(
                        index=idx,
                        status=413,
                        error={"code": "PAYLOAD_TOO_LARGE", "message": exc.message},
                    )
                )
            except PreprocessingError as exc:
                results.append(
                    BatchCallItemResult(
                        index=idx,
                        status=422,
                        error={"code": "VALIDATION_ERROR", "message": exc.message},
                    )
                )
            except CallConflictError as exc:
                results.append(
                    BatchCallItemResult(
                        index=idx,
                        status=409,
                        error={"code": "CALL_CONFLICT", "message": exc.message},
                    )
                )
            except SystemNotSeededError as exc:
                results.append(
                    BatchCallItemResult(
                        index=idx,
                        status=503,
                        error={"code": "SYSTEM_NOT_SEEDED", "message": str(exc)},
                    )
                )

    return BatchCallSubmitResponse(results=results)


@router.get("", response_model=CallListResponse)
def list_calls(
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    verdict: Verdict | None = None,
    risk_level: RiskLevel | None = None,
    status: AnalysisStatus | None = None,
    agent_id: str | None = None,
    q: str | None = None,
    needs_attention: bool | None = None,
    is_demo: bool | None = None,
    sort: str = Query(default="started_at", pattern="^(started_at|risk_score)$"),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> CallListResponse:
    clauses: list[str] = ["1=1"]
    params: dict[str, Any] = {"limit": limit + 1}

    if from_ts is not None:
        clauses.append("c.started_at >= :from_ts")
        params["from_ts"] = from_ts
    if to_ts is not None:
        clauses.append("c.started_at <= :to_ts")
        params["to_ts"] = to_ts
    if verdict is not None:
        clauses.append("ca.verdict = CAST(:verdict AS verdict)")
        params["verdict"] = verdict.value
    if risk_level is not None:
        clauses.append("ca.risk_level = CAST(:risk_level AS risk_level)")
        params["risk_level"] = risk_level.value
    if status is not None:
        clauses.append("ca.status = CAST(:status AS analysis_status)")
        params["status"] = status.value
    if agent_id:
        clauses.append("c.agent_id = :agent_id")
        params["agent_id"] = agent_id
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        clauses.append("c.external_call_id ILIKE :q ESCAPE '\\'")
        params["q"] = f"{escaped}%"
    if needs_attention is True:
        clauses.append(
            "(ca.status IN ('PARTIAL', 'FAILED') OR ca.verdict = 'NEEDS_REVIEW')"
        )
    if is_demo is not None:
        clauses.append("c.is_demo = :is_demo")
        params["is_demo"] = is_demo

    if cursor:
        cur = _decode_cursor(cursor)
        cur_id = UUID(str(cur["id"]))
        params["cur_id"] = cur_id
        if sort == "risk_score":
            cur_score = int(cur.get("risk_score", -1))
            params["cur_score"] = cur_score
            score_expr = "COALESCE(ca.risk_score, -1)"
            if order == "desc":
                clauses.append(f"({score_expr}, c.id) < (:cur_score, :cur_id)")
            else:
                clauses.append(f"({score_expr}, c.id) > (:cur_score, :cur_id)")
        else:
            cur_started = datetime.fromisoformat(str(cur["started_at"]))
            params["cur_started"] = cur_started
            if order == "desc":
                clauses.append("(c.started_at, c.id) < (:cur_started, :cur_id)")
            else:
                clauses.append("(c.started_at, c.id) > (:cur_started, :cur_id)")

    dir_sql = "DESC" if order == "desc" else "ASC"
    if sort == "risk_score":
        order_sql = f"COALESCE(ca.risk_score, -1) {dir_sql}, c.id {dir_sql}"
    else:
        order_sql = f"c.started_at {dir_sql}, c.id {dir_sql}"

    where_sql = " AND ".join(clauses)
    rows = session.execute(
        text(
            f"""
            SELECT
                c.id AS call_id,
                c.source_system,
                c.external_call_id,
                c.agent_id,
                c.customer_ref,
                c.is_demo,
                c.started_at,
                c.duration_seconds,
                c.turn_count,
                ca.status,
                ca.verdict,
                ca.risk_score,
                ca.risk_level,
                ca.ai_coverage,
                COALESCE(vc.violation_count, 0) AS violation_count
            FROM calls c
            LEFT JOIN call_analyses ca ON ca.id = c.current_analysis_id
            LEFT JOIN LATERAL (
                SELECT COUNT(*) AS violation_count
                FROM violations v
                WHERE v.analysis_id = ca.id
            ) vc ON true
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT :limit
            """
        ),
        params,
    ).mappings().all()

    has_more = len(rows) > limit
    page_rows = rows[:limit]

    items: list[CallSummaryItem] = []
    for r in page_rows:
        cov = AiCoverage(r["ai_coverage"]) if r["ai_coverage"] else None
        items.append(
            CallSummaryItem(
                call_id=UUID(str(r["call_id"])),
                source_system=r["source_system"],
                external_call_id=r["external_call_id"],
                agent_id=r["agent_id"],
                customer_ref=r["customer_ref"],
                is_demo=bool(r["is_demo"]),
                started_at=r["started_at"],
                duration_seconds=r["duration_seconds"],
                turn_count=int(r["turn_count"]),
                status=AnalysisStatus(r["status"]) if r["status"] else None,
                verdict=Verdict(r["verdict"]) if r["verdict"] else None,
                risk_score=r["risk_score"],
                risk_level=RiskLevel(r["risk_level"]) if r["risk_level"] else None,
                ai_coverage=cov,
                ai_evaluation_status=derive_ai_evaluation_status(cov) if cov else None,
                violation_count=int(r["violation_count"] or 0),
            )
        )

    next_cursor: str | None = None
    if has_more and items:
        last = items[-1]
        if sort == "risk_score":
            next_cursor = _encode_cursor(
                {
                    "risk_score": last.risk_score if last.risk_score is not None else -1,
                    "id": str(last.call_id),
                }
            )
        else:
            next_cursor = _encode_cursor(
                {"started_at": last.started_at.isoformat(), "id": str(last.call_id)}
            )

    return CallListResponse(items=items, next_cursor=next_cursor)


@router.get("/{call_id}", response_model=CallDetailResponse)
def get_call_detail(
    call_id: UUID,
    analysis_version: int | None = Query(default=None, ge=1),
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> CallDetailResponse:
    call_row = session.execute(select(Call).where(Call.id == call_id)).scalar_one_or_none()
    if call_row is None:
        raise ApiError(status_code=404, code="CALL_NOT_FOUND", message=f"Call {call_id} not found.")

    analysis_row: CallAnalysis | None = None
    if analysis_version is not None:
        analysis_row = session.execute(
            select(CallAnalysis).where(
                CallAnalysis.call_id == call_id,
                CallAnalysis.analysis_version == analysis_version,
            )
        ).scalar_one_or_none()
    elif call_row.current_analysis_id is not None:
        analysis_row = session.execute(
            select(CallAnalysis).where(CallAnalysis.id == call_row.current_analysis_id)
        ).scalar_one_or_none()

    violations_out: list[ViolationOut] = []
    breakdown_out: list[ScoreBreakdownItem] = []

    if analysis_row is not None:
        profile = session.execute(
            select(ScoringProfile).where(ScoringProfile.id == analysis_row.scoring_profile_id)
        ).scalar_one_or_none()
        sev_map = (
            {k: Decimal(str(v)) for k, v in profile.severity_values.items()}
            if profile
            else DEFAULT_SEVERITY_VALUES
        )
        weight_map = (
            {k: Decimal(str(v)) for k, v in profile.category_weights.items()}
            if profile
            else DEFAULT_CATEGORY_WEIGHTS
        )

        viol_rows = session.execute(
            text(
                """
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
                WHERE v.analysis_id = :analysis_id
                ORDER BY v.evidence_turn_index ASC NULLS LAST, v.evidence_start ASC NULLS LAST, v.created_at ASC
                """
            ),
            {"analysis_id": analysis_row.id},
        ).mappings().all()

        for vr in viol_rows:
            cat = PolicyCategory(vr["category"])
            sev = Severity(vr["severity"])
            conf = Decimal(str(vr["confidence"]))
            violations_out.append(
                ViolationOut(
                    id=UUID(str(vr["id"])),
                    analysis_id=UUID(str(vr["analysis_id"])),
                    call_id=UUID(str(vr["call_id"])),
                    policy_id=UUID(str(vr["policy_id"])),
                    policy_key=vr["policy_key"],
                    policy_name=vr["policy_name"],
                    source=ViolationSource(vr["source"]),
                    category=cat,
                    severity=sev,
                    confidence=conf,
                    review_status=ReviewStatus(vr["review_status"]),
                    description=vr["description"],
                    evidence_type=EvidenceType(vr["evidence_type"]),
                    evidence_turn_index=vr["evidence_turn_index"],
                    evidence_start=vr["evidence_start"],
                    evidence_end=vr["evidence_end"],
                    evidence_text=vr["evidence_text"],
                    evidence_detail=vr["evidence_detail"],
                    created_at=vr["created_at"],
                )
            )
            s_val = sev_map.get(sev.value, Decimal("0"))
            w_val = weight_map.get(cat.value, Decimal("0"))
            p_i = (s_val * w_val * conf).quantize(Decimal("0.0001"))
            breakdown_out.append(
                ScoreBreakdownItem(
                    violation_id=UUID(str(vr["id"])),
                    policy_key=vr["policy_key"],
                    category=cat,
                    severity=sev,
                    severity_value=s_val,
                    category_weight=w_val,
                    confidence=conf,
                    p_i=p_i,
                )
            )

    open_incident_id = session.execute(
        select(Incident.id).where(Incident.call_id == call_id)
    ).scalar_one_or_none()

    return CallDetailResponse(
        call_id=call_row.id,
        source_system=call_row.source_system,
        external_call_id=call_row.external_call_id,
        agent_id=call_row.agent_id,
        customer_ref=call_row.customer_ref,
        is_demo=call_row.is_demo,
        started_at=call_row.started_at,
        duration_seconds=call_row.duration_seconds,
        turn_count=call_row.turn_count,
        created_at=call_row.created_at,
        transcript=[RedactedTurnOut.model_validate(t) for t in call_row.transcript],
        pii_summary=PiiSummaryOut.model_validate(call_row.pii_summary or {}),
        current_analysis=_analysis_to_out(analysis_row) if analysis_row else None,
        violations=violations_out,
        score_breakdown=breakdown_out,
        open_incident_id=open_incident_id,
    )


@router.get("/{call_id}/analyses", response_model=CallAnalysesResponse)
def get_call_analyses(
    call_id: UUID,
    _actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
) -> CallAnalysesResponse:
    exists = session.execute(select(Call.id).where(Call.id == call_id)).scalar_one_or_none()
    if exists is None:
        raise ApiError(status_code=404, code="CALL_NOT_FOUND", message=f"Call {call_id} not found.")

    rows = (
        session.execute(
            select(CallAnalysis)
            .where(CallAnalysis.call_id == call_id)
            .order_by(CallAnalysis.analysis_version.desc())
        )
        .scalars()
        .all()
    )
    return CallAnalysesResponse(
        call_id=call_id,
        analyses=[_analysis_to_out(r) for r in rows],
    )


@router.post("/{call_id}/reprocess", response_model=ReprocessResponse, status_code=202)
def reprocess_call(
    call_id: UUID,
    payload: ReprocessRequest,
    request: Request,
    actor: str = Depends(require_dashboard_key),
    session: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ReprocessResponse:
    req_id = get_request_id(request)
    try:
        res = request_reprocess(
            session,
            call_id=call_id,
            reason=payload.reason,
            settings=settings,
            actor=actor,
            request_id=req_id,
        )
    except CallNotFoundError as exc:
        raise ApiError(status_code=404, code="CALL_NOT_FOUND", message=str(exc)) from exc
    except ReprocessConflictError as exc:
        raise ApiError(status_code=409, code=exc.code, message=exc.message) from exc
    except SystemNotSeededError as exc:
        raise ApiError(status_code=503, code="SYSTEM_NOT_SEEDED", message=str(exc)) from exc

    return ReprocessResponse(
        call_id=res.call_id,
        analysis_id=res.analysis_id,
        analysis_version=res.analysis_version,
        status=res.status,
    )
