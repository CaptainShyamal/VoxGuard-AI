"""Initial VoxGuard AI schema with constraints, triggers, and deny-all RLS.

Revision ID: 20261206_0001
Revises:
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261206_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto;")

    analysis_status = postgresql.ENUM(
        "PENDING", "RUNNING", "COMPLETED", "PARTIAL", "FAILED", name="analysis_status", create_type=False
    )
    verdict = postgresql.ENUM(
        "COMPLIANT", "NON_COMPLIANT", "NEEDS_REVIEW", "INCOMPLETE", name="verdict", create_type=False
    )
    risk_level = postgresql.ENUM("LOW", "MEDIUM", "HIGH", "CRITICAL", name="risk_level", create_type=False)
    severity = postgresql.ENUM("LOW", "MEDIUM", "HIGH", "CRITICAL", name="severity", create_type=False)
    rule_type = postgresql.ENUM(
        "PATTERN_FORBIDDEN",
        "DISCLOSURE_REQUIRED",
        "ESCALATION_REQUIRED",
        "PII_DISCLOSURE",
        "AI_CONTEXTUAL",
        name="rule_type",
        create_type=False,
    )
    ai_coverage = postgresql.ENUM(
        "NOT_REQUIRED",
        "FULL",
        "TIMEOUT",
        "UNAVAILABLE",
        "INVALID_OUTPUT",
        "EGRESS_BLOCKED",
        name="ai_coverage",
        create_type=False,
    )
    job_status = postgresql.ENUM(
        "QUEUED", "LEASED", "SUCCEEDED", "FAILED", "DEAD", name="job_status", create_type=False
    )
    incident_status = postgresql.ENUM(
        "OPEN", "INVESTIGATING", "RESOLVED", "FALSE_POSITIVE", name="incident_status", create_type=False
    )

    for enum_type in (
        analysis_status,
        verdict,
        risk_level,
        severity,
        rule_type,
        ai_coverage,
        job_status,
        incident_status,
    ):
        enum_type.create(op.get_bind(), checkfirst=True)

    # 1. calls (FK to call_analyses added after call_analyses exists)
    op.create_table(
        "calls",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source_system", sa.Text(), nullable=False),
        sa.Column("external_call_id", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("agent_id", sa.Text(), nullable=False),
        sa.Column("customer_ref", sa.Text(), nullable=True),
        sa.Column("is_demo", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("turn_count", sa.Integer(), nullable=False),
        sa.Column("transcript", postgresql.JSONB(), nullable=False),
        sa.Column("pii_summary", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("current_analysis_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("source_system", "external_call_id", name="uq_calls_natural_key"),
        sa.CheckConstraint("length(source_system) BETWEEN 1 AND 64", name="chk_calls_source_len"),
        sa.CheckConstraint("length(external_call_id) BETWEEN 1 AND 128", name="chk_calls_external_id_len"),
        sa.CheckConstraint("started_at <= now() + interval '1 day'", name="chk_calls_started_at"),
        sa.CheckConstraint("duration_seconds IS NULL OR duration_seconds >= 0", name="chk_calls_duration"),
        sa.CheckConstraint("turn_count BETWEEN 1 AND 2000", name="chk_calls_turn_count"),
    )
    op.create_index("ix_calls_started_at_id", "calls", [sa.text("started_at DESC"), "id"])
    op.create_index("ix_calls_agent_started", "calls", ["agent_id", sa.text("started_at DESC")])
    op.create_index("ix_calls_current_analysis", "calls", ["current_analysis_id"])

    # 2. scoring_profiles
    op.create_table(
        "scoring_profiles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("version", sa.Integer(), nullable=False, unique=True),
        sa.Column("severity_values", postgresql.JSONB(), nullable=False),
        sa.Column("category_weights", postgresql.JSONB(), nullable=False),
        sa.Column("thresholds", postgresql.JSONB(), nullable=False),
        sa.Column("score_floors", postgresql.JSONB(), nullable=False),
        sa.Column("ai_confidence_threshold", sa.Numeric(3, 2), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("version >= 1", name="chk_scoring_profiles_version"),
        sa.CheckConstraint("ai_confidence_threshold BETWEEN 0 AND 1", name="chk_scoring_profiles_conf"),
    )
    op.create_index(
        "uq_scoring_profiles_active",
        "scoring_profiles",
        ["is_active"],
        unique=True,
        postgresql_where=sa.text("is_active = true"),
    )

    # 3. call_analyses
    op.create_table(
        "call_analyses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("call_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("calls.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("analysis_version", sa.Integer(), nullable=False),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("status", analysis_status, nullable=False, server_default=sa.text("'PENDING'")),
        sa.Column("verdict", verdict, nullable=True),
        sa.Column("risk_score", sa.SmallInteger(), nullable=True),
        sa.Column("risk_level", risk_level, nullable=True),
        sa.Column("score_is_lower_bound", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("ai_coverage", ai_coverage, nullable=False, server_default=sa.text("'NOT_REQUIRED'")),
        sa.Column(
            "scoring_profile_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("scoring_profiles.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("policy_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("policy_set_hash", sa.String(64), nullable=False),
        sa.Column("llm_provider", sa.Text(), nullable=True),
        sa.Column("llm_model", sa.Text(), nullable=True),
        sa.Column("llm_prompt_version", sa.Text(), nullable=True),
        sa.Column("llm_latency_ms", sa.Integer(), nullable=True),
        sa.Column("invariant_results", postgresql.JSONB(), nullable=True),
        sa.Column("llm_findings", postgresql.JSONB(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("requested_by", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("call_id", "analysis_version", name="uq_call_analyses_version"),
        sa.UniqueConstraint("id", "call_id", name="uq_call_analyses_id_call"),
        sa.CheckConstraint("analysis_version >= 1", name="chk_analyses_version"),
        sa.CheckConstraint("trigger IN ('INGEST', 'REPROCESS', 'POLICY_CHANGE')", name="chk_analyses_trigger"),
        sa.CheckConstraint("risk_score IS NULL OR (risk_score BETWEEN 0 AND 100)", name="chk_analyses_score_range"),
        sa.CheckConstraint("llm_latency_ms IS NULL OR llm_latency_ms >= 0", name="chk_analyses_llm_latency"),
        sa.CheckConstraint(
            "(status IN ('COMPLETED', 'PARTIAL', 'FAILED')) = (finished_at IS NOT NULL)",
            name="chk_terminal_has_finished",
        ),
        sa.CheckConstraint(
            "verdict IS NULL OR verdict <> 'COMPLIANT' OR status = 'COMPLETED'",
            name="chk_compliant_only_if_completed",
        ),
        sa.CheckConstraint(
            "status <> 'FAILED' OR (risk_score IS NULL AND verdict = 'INCOMPLETE')",
            name="chk_failed_not_scored",
        ),
        sa.CheckConstraint(
            "status <> 'FAILED' OR error_code IS NOT NULL",
            name="chk_failed_has_error",
        ),
        sa.CheckConstraint("(risk_score IS NULL) = (risk_level IS NULL)", name="chk_score_level_pair"),
        sa.CheckConstraint(
            "status NOT IN ('PENDING', 'RUNNING') OR (verdict IS NULL AND risk_score IS NULL AND risk_level IS NULL)",
            name="chk_nonterminal_no_verdict",
        ),
    )
    op.create_index("ix_call_analyses_call_ver", "call_analyses", ["call_id", sa.text("analysis_version DESC")])
    op.create_index("ix_call_analyses_status_created", "call_analyses", ["status", "created_at"])
    op.create_index("ix_call_analyses_verdict_finished", "call_analyses", ["verdict", sa.text("finished_at DESC")])
    op.create_index("ix_call_analyses_level_finished", "call_analyses", ["risk_level", sa.text("finished_at DESC")])

    op.create_foreign_key(
        "fk_calls_current_analysis",
        "calls",
        "call_analyses",
        ["current_analysis_id"],
        ["id"],
        deferrable=True,
        initially="DEFERRED",
    )

    # 4. policies
    op.create_table(
        "policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("policy_key", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("severity", severity, nullable=False),
        sa.Column("rule_type", rule_type, nullable=False),
        sa.Column("is_critical", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("definition", postgresql.JSONB(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("policy_key", "version", name="uq_policies_key_version"),
        sa.CheckConstraint("version >= 1", name="chk_policies_version"),
        sa.CheckConstraint(
            "category IN ('SENSITIVE_INFO_DISCLOSURE','UNAUTHORIZED_FINANCIAL_GUARANTEE',"
            "'MISLEADING_FINANCIAL_CLAIM','FAILURE_TO_ESCALATE','UNAUTHORIZED_COMMITMENT',"
            "'CONTEXT_DEPENDENT','MISSING_MANDATORY_DISCLOSURE','ABUSIVE_COMMUNICATION')",
            name="chk_policies_category",
        ),
        sa.CheckConstraint("NOT is_critical OR rule_type <> 'AI_CONTEXTUAL'", name="chk_policies_critical_not_ai"),
        sa.CheckConstraint("NOT is_critical OR severity = 'CRITICAL'", name="chk_policies_critical_severity"),
    )
    op.create_index(
        "uq_policies_active_key",
        "policies",
        ["policy_key"],
        unique=True,
        postgresql_where=sa.text("enabled = true"),
    )
    op.create_index("ix_policies_category", "policies", ["category"])
    op.create_index("ix_policies_enabled_type", "policies", ["enabled", "rule_type"])

    # 5. violations
    op.create_table(
        "violations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("analysis_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("call_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("policy_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("policies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("severity", severity, nullable=False),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=False),
        sa.Column("review_status", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("evidence_type", sa.Text(), nullable=False),
        sa.Column("evidence_turn_index", sa.Integer(), nullable=True),
        sa.Column("evidence_start", sa.Integer(), nullable=True),
        sa.Column("evidence_end", sa.Integer(), nullable=True),
        sa.Column("evidence_text", sa.Text(), nullable=True),
        sa.Column("evidence_detail", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["analysis_id", "call_id"],
            ["call_analyses.id", "call_analyses.call_id"],
            ondelete="RESTRICT",
            name="fk_violations_analysis_call",
        ),
        sa.CheckConstraint("source IN ('DETERMINISTIC', 'AI')", name="chk_violations_source"),
        sa.CheckConstraint(
            "category IN ('SENSITIVE_INFO_DISCLOSURE','UNAUTHORIZED_FINANCIAL_GUARANTEE',"
            "'MISLEADING_FINANCIAL_CLAIM','FAILURE_TO_ESCALATE','UNAUTHORIZED_COMMITMENT',"
            "'CONTEXT_DEPENDENT','MISSING_MANDATORY_DISCLOSURE','ABUSIVE_COMMUNICATION')",
            name="chk_violations_category",
        ),
        sa.CheckConstraint("confidence BETWEEN 0 AND 1", name="chk_violations_confidence"),
        sa.CheckConstraint("source <> 'DETERMINISTIC' OR confidence = 1", name="chk_violations_det_conf"),
        sa.CheckConstraint("review_status IN ('CONFIRMED', 'NEEDS_REVIEW')", name="chk_violations_review_status"),
        sa.CheckConstraint("evidence_type IN ('SPAN', 'ABSENCE')", name="chk_violations_evidence_type"),
        sa.CheckConstraint("evidence_turn_index IS NULL OR evidence_turn_index >= 0", name="chk_violations_turn_idx"),
        sa.CheckConstraint(
            "(evidence_type = 'SPAN' AND evidence_turn_index IS NOT NULL AND evidence_start IS NOT NULL "
            "AND evidence_start >= 0 AND evidence_end > evidence_start AND length(evidence_text) > 0) "
            "OR (evidence_type = 'ABSENCE' AND evidence_detail IS NOT NULL AND evidence_detail ? 'checked_turns')",
            name="chk_violations_evidence",
        ),
    )
    op.create_index(
        "uq_violations_dedup",
        "violations",
        [
            "analysis_id",
            "policy_id",
            sa.text("COALESCE(evidence_turn_index, -1)"),
            sa.text("COALESCE(evidence_start, -1)"),
            sa.text("COALESCE(evidence_end, -1)"),
        ],
        unique=True,
    )
    op.create_index("ix_violations_analysis", "violations", ["analysis_id"])
    op.create_index("ix_violations_call", "violations", ["call_id"])
    op.create_index("ix_violations_policy_created", "violations", ["policy_id", sa.text("created_at DESC")])
    op.create_index("ix_violations_cat_sev_created", "violations", ["category", "severity", sa.text("created_at DESC")])

    # 6. incidents
    op.create_table(
        "incidents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("call_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("calls.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("first_analysis_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("call_analyses.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("latest_analysis_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("call_analyses.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("severity", severity, nullable=False),
        sa.Column("status", incident_status, nullable=False, server_default=sa.text("'OPEN'")),
        sa.Column("assignee", sa.Text(), nullable=True),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status IN ('RESOLVED', 'FALSE_POSITIVE')) = (resolved_at IS NOT NULL)",
            name="chk_incidents_resolved_at",
        ),
        sa.CheckConstraint(
            "status NOT IN ('RESOLVED', 'FALSE_POSITIVE') OR "
            "(resolution_notes IS NOT NULL AND length(btrim(resolution_notes)) > 0)",
            name="chk_incidents_resolution_notes",
        ),
    )
    op.create_index("ix_incidents_status_sev_opened", "incidents", ["status", "severity", sa.text("opened_at DESC")])
    op.create_index("ix_incidents_assignee_status", "incidents", ["assignee", "status"])

    # 7. incident_events
    op.create_table(
        "incident_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column("incident_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("incidents.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("from_status", incident_status, nullable=True),
        sa.Column("to_status", incident_status, nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "event_type IN ('CREATED', 'STATUS_CHANGED', 'NOTE_ADDED', 'ASSIGNED', 'LINKED_ANALYSIS')",
            name="chk_incident_events_type",
        ),
        sa.CheckConstraint(
            "event_type <> 'NOTE_ADDED' OR (note IS NOT NULL AND length(btrim(note)) > 0)",
            name="chk_incident_events_note",
        ),
    )
    op.create_index("ix_incident_events_incident_id", "incident_events", ["incident_id", "id"])

    # 8. audit_logs
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("call_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("calls.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("request_id", sa.Text(), nullable=True),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_audit_logs_call_id", "audit_logs", ["call_id", "id"])
    op.create_index("ix_audit_logs_event_occurred", "audit_logs", ["event_type", sa.text("occurred_at DESC")])
    op.create_index("ix_audit_logs_entity", "audit_logs", ["entity_type", "entity_id"])

    # 9. processing_jobs
    op.create_table(
        "processing_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("call_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("calls.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("analysis_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("call_analyses.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("status", job_status, nullable=False, server_default=sa.text("'QUEUED'")),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default=sa.text("3")),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("locked_by", sa.Text(), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("attempts >= 0 AND attempts <= max_attempts", name="chk_jobs_attempts"),
        sa.CheckConstraint("max_attempts >= 1", name="chk_jobs_max_attempts"),
        sa.CheckConstraint("(status = 'LEASED') = (lease_expires_at IS NOT NULL)", name="chk_jobs_lease"),
    )
    op.create_index(
        "ix_jobs_queued_available",
        "processing_jobs",
        ["available_at", "created_at"],
        postgresql_where=sa.text("status = 'QUEUED'"),
    )
    op.create_index(
        "ix_jobs_leased_expiry",
        "processing_jobs",
        ["lease_expires_at"],
        postgresql_where=sa.text("status = 'LEASED'"),
    )
    op.create_index("ix_jobs_call_id", "processing_jobs", ["call_id"])

    # Trigger functions & immutability triggers
    op.execute(
        """
        CREATE OR REPLACE FUNCTION fn_prevent_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'Table % is append-only/immutable (% forbidden)', TG_TABLE_NAME, TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        """
    )

    op.execute(
        """
        CREATE TRIGGER trg_violations_immutable
        BEFORE UPDATE OR DELETE ON violations
        FOR EACH ROW EXECUTE FUNCTION fn_prevent_mutation();
        """
    )

    op.execute(
        """
        CREATE TRIGGER trg_incident_events_immutable
        BEFORE UPDATE OR DELETE ON incident_events
        FOR EACH ROW EXECUTE FUNCTION fn_prevent_mutation();
        """
    )

    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_immutable
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION fn_prevent_mutation();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_no_truncate
        BEFORE TRUNCATE ON audit_logs
        FOR EACH STATEMENT EXECUTE FUNCTION fn_prevent_mutation();
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION fn_call_analyses_immutable()
        RETURNS TRIGGER AS $$
        BEGIN
            IF OLD.status IN ('COMPLETED', 'PARTIAL', 'FAILED') THEN
                RAISE EXCEPTION 'Terminal call_analyses row % is immutable (% forbidden)', OLD.id, TG_OP;
            END IF;
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_call_analyses_immutable
        BEFORE UPDATE OR DELETE ON call_analyses
        FOR EACH ROW EXECUTE FUNCTION fn_call_analyses_immutable();
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION fn_policies_immutable()
        RETURNS TRIGGER AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Policy versions are immutable (DELETE forbidden)';
            END IF;
            IF (
                OLD.id IS DISTINCT FROM NEW.id OR
                OLD.policy_key IS DISTINCT FROM NEW.policy_key OR
                OLD.version IS DISTINCT FROM NEW.version OR
                OLD.name IS DISTINCT FROM NEW.name OR
                OLD.description IS DISTINCT FROM NEW.description OR
                OLD.category IS DISTINCT FROM NEW.category OR
                OLD.severity IS DISTINCT FROM NEW.severity OR
                OLD.rule_type IS DISTINCT FROM NEW.rule_type OR
                OLD.is_critical IS DISTINCT FROM NEW.is_critical OR
                OLD.definition IS DISTINCT FROM NEW.definition OR
                OLD.content_hash IS DISTINCT FROM NEW.content_hash OR
                OLD.created_by IS DISTINCT FROM NEW.created_by OR
                OLD.created_at IS DISTINCT FROM NEW.created_at
            ) THEN
                RAISE EXCEPTION 'Policy % v% is immutable except for enabled flag; create a new version', OLD.policy_key, OLD.version;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_policies_immutable
        BEFORE UPDATE OR DELETE ON policies
        FOR EACH ROW EXECUTE FUNCTION fn_policies_immutable();
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION fn_require_terminal_analysis_audit()
        RETURNS TRIGGER AS $$
        BEGIN
            IF NEW.status IN ('COMPLETED', 'PARTIAL', 'FAILED') THEN
                IF NOT EXISTS (
                    SELECT 1 FROM audit_logs al
                    WHERE al.entity_type = 'analysis'
                      AND al.entity_id = NEW.id
                      AND al.event_type IN ('ANALYSIS_COMPLETED', 'ANALYSIS_PARTIAL', 'ANALYSIS_FAILED')
                ) THEN
                    RAISE EXCEPTION 'Invariant I8 breach: terminal analysis % requires terminal audit_logs row in same transaction', NEW.id;
                END IF;
            END IF;
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER trg_call_analyses_require_audit
        AFTER INSERT OR UPDATE OF status ON call_analyses
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION fn_require_terminal_analysis_audit();
        """
    )

    # Enable deny-all RLS on all tables for Supabase PostgREST safety.
    for tbl in (
        "calls",
        "scoring_profiles",
        "call_analyses",
        "policies",
        "violations",
        "incidents",
        "incident_events",
        "audit_logs",
        "processing_jobs",
    ):
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_call_analyses_require_audit ON call_analyses;")
    op.execute("DROP FUNCTION IF EXISTS fn_require_terminal_analysis_audit();")
    op.execute("DROP TRIGGER IF EXISTS trg_policies_immutable ON policies;")
    op.execute("DROP FUNCTION IF EXISTS fn_policies_immutable();")
    op.execute("DROP TRIGGER IF EXISTS trg_call_analyses_immutable ON call_analyses;")
    op.execute("DROP FUNCTION IF EXISTS fn_call_analyses_immutable();")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_truncate ON audit_logs;")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;")
    op.execute("DROP TRIGGER IF EXISTS trg_incident_events_immutable ON incident_events;")
    op.execute("DROP TRIGGER IF EXISTS trg_violations_immutable ON violations;")
    op.execute("DROP FUNCTION IF EXISTS fn_prevent_mutation();")

    op.drop_table("processing_jobs")
    op.drop_table("audit_logs")
    op.drop_table("incident_events")
    op.drop_table("incidents")
    op.drop_table("violations")
    op.drop_table("policies")
    op.drop_constraint("fk_calls_current_analysis", "calls", type_="foreignkey")
    op.drop_table("call_analyses")
    op.drop_table("scoring_profiles")
    op.drop_table("calls")

    for enum_name in (
        "incident_status",
        "job_status",
        "ai_coverage",
        "rule_type",
        "severity",
        "risk_level",
        "verdict",
        "analysis_status",
    ):
        op.execute(f"DROP TYPE IF EXISTS {enum_name};")
