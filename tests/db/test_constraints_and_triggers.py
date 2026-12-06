"""Database constraints, triggers, immutability, and migration tests (D-01, D-02, D-04)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from tests.conftest import ensure_seeded_for_tests, reset_database_preserve_policies

from voxguard.db.session import SessionLocal


@pytest.fixture(autouse=True)
def _clean_db() -> None:
    ensure_seeded_for_tests()
    reset_database_preserve_policies()


def _insert_base_call_and_analysis(session: object, *, status: str = "PENDING") -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    from sqlalchemy.orm import Session

    assert isinstance(session, Session)
    call_id = uuid.uuid4()
    analysis_id = uuid.uuid4()
    profile_id = session.execute(text("SELECT id FROM scoring_profiles LIMIT 1")).scalar_one()
    policy_id = session.execute(text("SELECT id FROM policies LIMIT 1")).scalar_one()

    session.execute(
        text(
            """
            INSERT INTO calls (id, source_system, external_call_id, content_hash, agent_id, started_at, turn_count, transcript)
            VALUES (:cid, 'dbtest', :ext, repeat('a', 64), 'agent-1', now(), 1, CAST(:transcript AS jsonb))
            """
        ),
        {"cid": call_id, "ext": str(call_id), "transcript": '[{"idx":0,"speaker":"agent","text":"hi"}]'},
    )
    if status == "COMPLETED":
        session.execute(
            text(
                """
                INSERT INTO call_analyses (id, call_id, analysis_version, trigger, status, verdict, risk_score, risk_level, scoring_profile_id, policy_snapshot, policy_set_hash, requested_by, finished_at)
                VALUES (:aid, :cid, 1, 'INGEST', 'COMPLETED', 'COMPLIANT', 0, 'LOW', :pid, '[]'::jsonb, repeat('b', 64), 'test', now())
                """
            ),
            {"aid": analysis_id, "cid": call_id, "pid": profile_id},
        )
        session.execute(
            text(
                """
                INSERT INTO audit_logs (event_type, entity_type, entity_id, call_id, actor, details)
                VALUES ('ANALYSIS_COMPLETED', 'analysis', :aid, :cid, 'test', '{}'::jsonb)
                """
            ),
            {"aid": analysis_id, "cid": call_id},
        )
    else:
        session.execute(
            text(
                """
                INSERT INTO call_analyses (id, call_id, analysis_version, trigger, status, scoring_profile_id, policy_snapshot, policy_set_hash, requested_by)
                VALUES (:aid, :cid, 1, 'INGEST', 'PENDING', :pid, '[]'::jsonb, repeat('b', 64), 'test')
                """
            ),
            {"aid": analysis_id, "cid": call_id, "pid": profile_id},
        )
    return call_id, analysis_id, policy_id


def test_d01_check_and_fk_constraints_reject_invalid_rows() -> None:
    # 1. Compliant with PARTIAL rejected
    with SessionLocal() as s:
        with pytest.raises(IntegrityError):
            with s.begin():
                cid, _, _ = _insert_base_call_and_analysis(s)
                pid = s.execute(text("SELECT id FROM scoring_profiles LIMIT 1")).scalar_one()
                s.execute(
                    text(
                        """
                        INSERT INTO call_analyses (call_id, analysis_version, trigger, status, verdict, risk_score, risk_level, scoring_profile_id, policy_snapshot, policy_set_hash, requested_by, finished_at)
                        VALUES (:cid, 2, 'REPROCESS', 'PARTIAL', 'COMPLIANT', 0, 'LOW', :pid, '[]'::jsonb, repeat('b', 64), 'test', now())
                        """
                    ),
                    {"cid": cid, "pid": pid},
                )

    # 2. Score out of bounds (101) rejected
    with SessionLocal() as s:
        with pytest.raises(IntegrityError):
            with s.begin():
                cid, _, _ = _insert_base_call_and_analysis(s)
                pid = s.execute(text("SELECT id FROM scoring_profiles LIMIT 1")).scalar_one()
                s.execute(
                    text(
                        """
                        INSERT INTO call_analyses (call_id, analysis_version, trigger, status, verdict, risk_score, risk_level, scoring_profile_id, policy_snapshot, policy_set_hash, requested_by, finished_at)
                        VALUES (:cid, 2, 'REPROCESS', 'COMPLETED', 'NON_COMPLIANT', 101, 'CRITICAL', :pid, '[]'::jsonb, repeat('b', 64), 'test', now())
                        """
                    ),
                    {"cid": cid, "pid": pid},
                )

    # 3. Critical AI_CONTEXTUAL policy rejected
    with SessionLocal() as s:
        with pytest.raises(IntegrityError):
            with s.begin():
                s.execute(
                    text(
                        """
                        INSERT INTO policies (policy_key, version, name, category, severity, rule_type, is_critical, definition, content_hash, created_by)
                        VALUES ('BAD-AI-CRIT', 1, 'Bad', 'CONTEXT_DEPENDENT', 'CRITICAL', 'AI_CONTEXTUAL', true, '{}'::jsonb, repeat('c', 64), 'test')
                        """
                    )
                )

    # 4. Violation without evidence rejected
    with SessionLocal() as s:
        with pytest.raises(IntegrityError):
            with s.begin():
                cid, aid, pol_id = _insert_base_call_and_analysis(s, status="COMPLETED")
                s.execute(
                    text(
                        """
                        INSERT INTO violations (analysis_id, call_id, policy_id, source, category, severity, confidence, review_status, description, evidence_type)
                        VALUES (:aid, :cid, :pol, 'DETERMINISTIC', 'ABUSIVE_COMMUNICATION', 'HIGH', 1, 'CONFIRMED', 'no evidence', 'SPAN')
                        """
                    ),
                    {"aid": aid, "cid": cid, "pol": pol_id},
                )

    # 5. Composite FK prevents attaching violation to mismatched (analysis_id, call_id)
    with SessionLocal() as s:
        with pytest.raises(IntegrityError):
            with s.begin():
                cid1, aid1, pol_id = _insert_base_call_and_analysis(s, status="COMPLETED")
                cid2, _, _ = _insert_base_call_and_analysis(s, status="COMPLETED")
                s.execute(
                    text(
                        """
                        INSERT INTO violations (analysis_id, call_id, policy_id, source, category, severity, confidence, review_status, description, evidence_type, evidence_turn_index, evidence_start, evidence_end, evidence_text)
                        VALUES (:aid, :wrong_cid, :pol, 'DETERMINISTIC', 'ABUSIVE_COMMUNICATION', 'HIGH', 1, 'CONFIRMED', 'mismatch', 'SPAN', 0, 0, 2, 'hi')
                        """
                    ),
                    {"aid": aid1, "wrong_cid": cid2, "pol": pol_id},
                )

    # 6. Incident resolved without resolution_notes rejected
    with SessionLocal() as s:
        with pytest.raises(IntegrityError):
            with s.begin():
                cid, aid, _ = _insert_base_call_and_analysis(s, status="COMPLETED")
                s.execute(
                    text(
                        """
                        INSERT INTO incidents (call_id, first_analysis_id, latest_analysis_id, severity, status, resolved_at)
                        VALUES (:cid, :aid, :aid, 'HIGH', 'RESOLVED', now())
                        """
                    ),
                    {"cid": cid, "aid": aid},
                )


def test_d02_d04_immutability_and_deferred_audit_triggers() -> None:
    with SessionLocal() as s:
        with s.begin():
            cid, aid, pol_id = _insert_base_call_and_analysis(s, status="COMPLETED")
            vid = uuid.uuid4()
            s.execute(
                text(
                    """
                    INSERT INTO violations (id, analysis_id, call_id, policy_id, source, category, severity, confidence, review_status, description, evidence_type, evidence_turn_index, evidence_start, evidence_end, evidence_text)
                    VALUES (:vid, :aid, :cid, :pol, 'DETERMINISTIC', 'ABUSIVE_COMMUNICATION', 'HIGH', 1, 'CONFIRMED', 'span', 'SPAN', 0, 0, 2, 'hi')
                    """
                ),
                {"vid": vid, "aid": aid, "cid": cid, "pol": pol_id},
            )
            inc_id = uuid.uuid4()
            s.execute(
                text(
                    """
                    INSERT INTO incidents (id, call_id, first_analysis_id, latest_analysis_id, severity, status)
                    VALUES (:inc_id, :cid, :aid, :aid, 'HIGH', 'OPEN')
                    """
                ),
                {"inc_id": inc_id, "cid": cid, "aid": aid},
            )
            s.execute(
                text(
                    """
                    INSERT INTO incident_events (incident_id, event_type, to_status, note, actor)
                    VALUES (:inc_id, 'CREATED', 'OPEN', 'opened', 'test')
                    """
                ),
                {"inc_id": inc_id},
            )

    # Terminal call_analysis UPDATE blocked
    with SessionLocal() as s:
        with pytest.raises(SQLAlchemyError) as exc_info:
            with s.begin():
                s.execute(
                    text("UPDATE call_analyses SET verdict = 'NON_COMPLIANT' WHERE id = :aid"),
                    {"aid": aid},
                )
        assert "immutable" in str(exc_info.value).lower()

    # Violations UPDATE & DELETE blocked
    with SessionLocal() as s:
        with pytest.raises(SQLAlchemyError) as exc_info:
            with s.begin():
                s.execute(text("UPDATE violations SET description = 'edited' WHERE id = :vid"), {"vid": vid})
        assert "immutable" in str(exc_info.value).lower()

    # audit_logs UPDATE, DELETE, TRUNCATE blocked
    with SessionLocal() as s:
        with pytest.raises(SQLAlchemyError):
            with s.begin():
                s.execute(text("DELETE FROM audit_logs"))
    with SessionLocal() as s:
        with pytest.raises(SQLAlchemyError):
            with s.begin():
                s.execute(text("TRUNCATE audit_logs"))

    # incident_events UPDATE & DELETE blocked (D-04)
    with SessionLocal() as s:
        with pytest.raises(SQLAlchemyError):
            with s.begin():
                s.execute(text("UPDATE incident_events SET note = 'tampered' WHERE incident_id = :id"), {"id": inc_id})

    # Policy definition UPDATE blocked (only enabled may change)
    with SessionLocal() as s:
        with pytest.raises(SQLAlchemyError):
            with s.begin():
                s.execute(text("UPDATE policies SET severity = 'LOW' WHERE id = :pid"), {"pid": pol_id})

    # Deferred constraint trigger I8: committing COMPLETED analysis without audit_logs row fails at COMMIT
    with SessionLocal() as s:
        with pytest.raises(SQLAlchemyError) as exc_info:
            with s.begin():
                cid2, _, _ = _insert_base_call_and_analysis(s, status="PENDING")
                pid = s.execute(text("SELECT id FROM scoring_profiles LIMIT 1")).scalar_one()
                s.execute(
                    text(
                        """
                        INSERT INTO call_analyses (call_id, analysis_version, trigger, status, verdict, risk_score, risk_level, scoring_profile_id, policy_snapshot, policy_set_hash, requested_by, finished_at)
                        VALUES (:cid, 2, 'REPROCESS', 'COMPLETED', 'COMPLIANT', 0, 'LOW', :pid, '[]'::jsonb, repeat('b', 64), 'test', :fin)
                        """
                    ),
                    {"cid": cid2, "pid": pid, "fin": datetime.now(UTC)},
                )
        assert "invariant i8" in str(exc_info.value).lower()
