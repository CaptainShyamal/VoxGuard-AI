"""SQLAlchemy ORM models matching docs/DATABASE_SCHEMA.md."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


ANALYSIS_STATUS_ENUM = Enum(
    "PENDING",
    "RUNNING",
    "COMPLETED",
    "PARTIAL",
    "FAILED",
    name="analysis_status",
    create_type=False,
)
VERDICT_ENUM = Enum(
    "COMPLIANT",
    "NON_COMPLIANT",
    "NEEDS_REVIEW",
    "INCOMPLETE",
    name="verdict",
    create_type=False,
)
RISK_LEVEL_ENUM = Enum(
    "LOW",
    "MEDIUM",
    "HIGH",
    "CRITICAL",
    name="risk_level",
    create_type=False,
)
SEVERITY_ENUM = Enum(
    "LOW",
    "MEDIUM",
    "HIGH",
    "CRITICAL",
    name="severity",
    create_type=False,
)
RULE_TYPE_ENUM = Enum(
    "PATTERN_FORBIDDEN",
    "DISCLOSURE_REQUIRED",
    "ESCALATION_REQUIRED",
    "PII_DISCLOSURE",
    "AI_CONTEXTUAL",
    name="rule_type",
    create_type=False,
)
AI_COVERAGE_ENUM = Enum(
    "NOT_REQUIRED",
    "FULL",
    "TIMEOUT",
    "UNAVAILABLE",
    "INVALID_OUTPUT",
    "EGRESS_BLOCKED",
    name="ai_coverage",
    create_type=False,
)
JOB_STATUS_ENUM = Enum(
    "QUEUED",
    "LEASED",
    "SUCCEEDED",
    "FAILED",
    "DEAD",
    name="job_status",
    create_type=False,
)
INCIDENT_STATUS_ENUM = Enum(
    "OPEN",
    "INVESTIGATING",
    "RESOLVED",
    "FALSE_POSITIVE",
    name="incident_status",
    create_type=False,
)

POLICY_CATEGORIES = (
    "SENSITIVE_INFO_DISCLOSURE",
    "UNAUTHORIZED_FINANCIAL_GUARANTEE",
    "MISLEADING_FINANCIAL_CLAIM",
    "FAILURE_TO_ESCALATE",
    "UNAUTHORIZED_COMMITMENT",
    "CONTEXT_DEPENDENT",
    "MISSING_MANDATORY_DISCLOSURE",
    "ABUSIVE_COMMUNICATION",
)


class Call(Base):
    __tablename__ = "calls"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    source_system: Mapped[str] = mapped_column(Text, nullable=False)
    external_call_id: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_id: Mapped[str] = mapped_column(Text, nullable=False)
    customer_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    turn_count: Mapped[int] = mapped_column(Integer, nullable=False)
    transcript: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    pii_summary: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    current_analysis_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("call_analyses.id", deferrable=True, initially="DEFERRED", name="fk_calls_current_analysis"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("source_system", "external_call_id", name="uq_calls_natural_key"),
        CheckConstraint("length(source_system) BETWEEN 1 AND 64", name="chk_calls_source_len"),
        CheckConstraint("length(external_call_id) BETWEEN 1 AND 128", name="chk_calls_external_id_len"),
        CheckConstraint("started_at <= now() + interval '1 day'", name="chk_calls_started_at"),
        CheckConstraint("duration_seconds IS NULL OR duration_seconds >= 0", name="chk_calls_duration"),
        CheckConstraint("turn_count BETWEEN 1 AND 2000", name="chk_calls_turn_count"),
        Index("ix_calls_started_at_id", started_at.desc(), id),
        Index("ix_calls_agent_started", agent_id, started_at.desc()),
        Index("ix_calls_current_analysis", current_analysis_id),
    )


class ScoringProfile(Base):
    __tablename__ = "scoring_profiles"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    severity_values: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    category_weights: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    thresholds: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    score_floors: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    ai_confidence_threshold: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("version >= 1", name="chk_scoring_profiles_version"),
        CheckConstraint("ai_confidence_threshold BETWEEN 0 AND 1", name="chk_scoring_profiles_conf"),
        Index(
            "uq_scoring_profiles_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active = true"),
        ),
    )


class CallAnalysis(Base):
    __tablename__ = "call_analyses"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    call_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("calls.id", ondelete="RESTRICT"), nullable=False
    )
    analysis_version: Mapped[int] = mapped_column(Integer, nullable=False)
    trigger: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(ANALYSIS_STATUS_ENUM, nullable=False, server_default=text("'PENDING'"))
    verdict: Mapped[str | None] = mapped_column(VERDICT_ENUM, nullable=True)
    risk_score: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    risk_level: Mapped[str | None] = mapped_column(RISK_LEVEL_ENUM, nullable=True)
    score_is_lower_bound: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    ai_coverage: Mapped[str] = mapped_column(
        AI_COVERAGE_ENUM, nullable=False, server_default=text("'NOT_REQUIRED'")
    )
    scoring_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("scoring_profiles.id", ondelete="RESTRICT"), nullable=False
    )
    policy_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    policy_set_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    llm_provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_model: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_prompt_version: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    invariant_results: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)
    llm_findings: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("call_id", "analysis_version", name="uq_call_analyses_version"),
        UniqueConstraint("id", "call_id", name="uq_call_analyses_id_call"),
        CheckConstraint("analysis_version >= 1", name="chk_analyses_version"),
        CheckConstraint("trigger IN ('INGEST', 'REPROCESS', 'POLICY_CHANGE')", name="chk_analyses_trigger"),
        CheckConstraint("risk_score IS NULL OR (risk_score BETWEEN 0 AND 100)", name="chk_analyses_score_range"),
        CheckConstraint("llm_latency_ms IS NULL OR llm_latency_ms >= 0", name="chk_analyses_llm_latency"),
        CheckConstraint(
            "(status IN ('COMPLETED', 'PARTIAL', 'FAILED')) = (finished_at IS NOT NULL)",
            name="chk_terminal_has_finished",
        ),
        CheckConstraint(
            "verdict IS NULL OR verdict <> 'COMPLIANT' OR status = 'COMPLETED'",
            name="chk_compliant_only_if_completed",
        ),
        CheckConstraint(
            "status <> 'FAILED' OR (risk_score IS NULL AND verdict = 'INCOMPLETE')",
            name="chk_failed_not_scored",
        ),
        CheckConstraint(
            "status <> 'FAILED' OR error_code IS NOT NULL",
            name="chk_failed_has_error",
        ),
        CheckConstraint(
            "(risk_score IS NULL) = (risk_level IS NULL)",
            name="chk_score_level_pair",
        ),
        CheckConstraint(
            "status NOT IN ('PENDING', 'RUNNING') OR (verdict IS NULL AND risk_score IS NULL AND risk_level IS NULL)",
            name="chk_nonterminal_no_verdict",
        ),
        Index("ix_call_analyses_call_ver", call_id, analysis_version.desc()),
        Index("ix_call_analyses_status_created", status, created_at),
        Index("ix_call_analyses_verdict_finished", verdict, finished_at.desc()),
        Index("ix_call_analyses_level_finished", risk_level, finished_at.desc()),
    )


class Policy(Base):
    __tablename__ = "policies"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    policy_key: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    category: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(SEVERITY_ENUM, nullable=False)
    rule_type: Mapped[str] = mapped_column(RULE_TYPE_ENUM, nullable=False)
    is_critical: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("policy_key", "version", name="uq_policies_key_version"),
        CheckConstraint("version >= 1", name="chk_policies_version"),
        CheckConstraint(
            "category IN ('SENSITIVE_INFO_DISCLOSURE','UNAUTHORIZED_FINANCIAL_GUARANTEE',"
            "'MISLEADING_FINANCIAL_CLAIM','FAILURE_TO_ESCALATE','UNAUTHORIZED_COMMITMENT',"
            "'CONTEXT_DEPENDENT','MISSING_MANDATORY_DISCLOSURE','ABUSIVE_COMMUNICATION')",
            name="chk_policies_category",
        ),
        CheckConstraint("NOT is_critical OR rule_type <> 'AI_CONTEXTUAL'", name="chk_policies_critical_not_ai"),
        CheckConstraint("NOT is_critical OR severity = 'CRITICAL'", name="chk_policies_critical_severity"),
        Index(
            "uq_policies_active_key",
            "policy_key",
            unique=True,
            postgresql_where=text("enabled = true"),
        ),
        Index("ix_policies_category", category),
        Index("ix_policies_enabled_type", enabled, rule_type),
    )


class Violation(Base):
    __tablename__ = "violations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    analysis_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    call_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("policies.id", ondelete="RESTRICT"), nullable=False
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(SEVERITY_ENUM, nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    review_status: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_type: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_turn_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidence_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidence_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    evidence_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_detail: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["analysis_id", "call_id"],
            ["call_analyses.id", "call_analyses.call_id"],
            ondelete="RESTRICT",
            name="fk_violations_analysis_call",
        ),
        CheckConstraint("source IN ('DETERMINISTIC', 'AI')", name="chk_violations_source"),
        CheckConstraint(
            "category IN ('SENSITIVE_INFO_DISCLOSURE','UNAUTHORIZED_FINANCIAL_GUARANTEE',"
            "'MISLEADING_FINANCIAL_CLAIM','FAILURE_TO_ESCALATE','UNAUTHORIZED_COMMITMENT',"
            "'CONTEXT_DEPENDENT','MISSING_MANDATORY_DISCLOSURE','ABUSIVE_COMMUNICATION')",
            name="chk_violations_category",
        ),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="chk_violations_confidence"),
        CheckConstraint("source <> 'DETERMINISTIC' OR confidence = 1", name="chk_violations_det_conf"),
        CheckConstraint("review_status IN ('CONFIRMED', 'NEEDS_REVIEW')", name="chk_violations_review_status"),
        CheckConstraint("evidence_type IN ('SPAN', 'ABSENCE')", name="chk_violations_evidence_type"),
        CheckConstraint(
            "evidence_turn_index IS NULL OR evidence_turn_index >= 0",
            name="chk_violations_turn_idx",
        ),
        CheckConstraint(
            "(evidence_type = 'SPAN' AND evidence_turn_index IS NOT NULL AND evidence_start IS NOT NULL "
            "AND evidence_start >= 0 AND evidence_end > evidence_start AND length(evidence_text) > 0) "
            "OR (evidence_type = 'ABSENCE' AND evidence_detail IS NOT NULL AND evidence_detail ? 'checked_turns')",
            name="chk_violations_evidence",
        ),
        Index(
            "uq_violations_dedup",
            "analysis_id",
            "policy_id",
            text("COALESCE(evidence_turn_index, -1)"),
            text("COALESCE(evidence_start, -1)"),
            text("COALESCE(evidence_end, -1)"),
            unique=True,
        ),
        Index("ix_violations_analysis", analysis_id),
        Index("ix_violations_call", call_id),
        Index("ix_violations_policy_created", policy_id, created_at.desc()),
        Index("ix_violations_cat_sev_created", category, severity, created_at.desc()),
    )


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    call_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("calls.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    first_analysis_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("call_analyses.id", ondelete="RESTRICT"), nullable=False
    )
    latest_analysis_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("call_analyses.id", ondelete="RESTRICT"), nullable=False
    )
    severity: Mapped[str] = mapped_column(SEVERITY_ENUM, nullable=False)
    status: Mapped[str] = mapped_column(
        INCIDENT_STATUS_ENUM, nullable=False, server_default=text("'OPEN'")
    )
    assignee: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "(status IN ('RESOLVED', 'FALSE_POSITIVE')) = (resolved_at IS NOT NULL)",
            name="chk_incidents_resolved_at",
        ),
        CheckConstraint(
            "status NOT IN ('RESOLVED', 'FALSE_POSITIVE') OR "
            "(resolution_notes IS NOT NULL AND length(btrim(resolution_notes)) > 0)",
            name="chk_incidents_resolution_notes",
        ),
        Index("ix_incidents_status_sev_opened", status, severity, opened_at.desc()),
        Index("ix_incidents_assignee_status", assignee, status),
    )


class IncidentEvent(Base):
    __tablename__ = "incident_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    incident_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("incidents.id", ondelete="RESTRICT"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    from_status: Mapped[str | None] = mapped_column(INCIDENT_STATUS_ENUM, nullable=True)
    to_status: Mapped[str | None] = mapped_column(INCIDENT_STATUS_ENUM, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "event_type IN ('CREATED', 'STATUS_CHANGED', 'NOTE_ADDED', 'ASSIGNED', 'LINKED_ANALYSIS')",
            name="chk_incident_events_type",
        ),
        CheckConstraint(
            "event_type <> 'NOTE_ADDED' OR (note IS NOT NULL AND length(btrim(note)) > 0)",
            name="chk_incident_events_note",
        ),
        Index("ix_incident_events_incident_id", incident_id, id),
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    event_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    call_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("calls.id", ondelete="RESTRICT"), nullable=True
    )
    actor: Mapped[str] = mapped_column(Text, nullable=False)
    request_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    __table_args__ = (
        Index("ix_audit_logs_call_id", call_id, id),
        Index("ix_audit_logs_event_occurred", event_type, occurred_at.desc()),
        Index("ix_audit_logs_entity", entity_type, entity_id),
    )


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    call_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("calls.id", ondelete="RESTRICT"), nullable=False
    )
    analysis_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("call_analyses.id", ondelete="RESTRICT"), nullable=False, unique=True
    )
    status: Mapped[str] = mapped_column(JOB_STATUS_ENUM, nullable=False, server_default=text("'QUEUED'"))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("3"))
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    locked_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("attempts >= 0 AND attempts <= max_attempts", name="chk_jobs_attempts"),
        CheckConstraint("max_attempts >= 1", name="chk_jobs_max_attempts"),
        CheckConstraint("(status = 'LEASED') = (lease_expires_at IS NOT NULL)", name="chk_jobs_lease"),
        Index(
            "ix_jobs_queued_available",
            available_at,
            created_at,
            postgresql_where=text("status = 'QUEUED'"),
        ),
        Index(
            "ix_jobs_leased_expiry",
            lease_expires_at,
            postgresql_where=text("status = 'LEASED'"),
        ),
        Index("ix_jobs_call_id", call_id),
    )
