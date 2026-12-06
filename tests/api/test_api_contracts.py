"""API contract, auth, keyset pagination, policy/incident lifecycle, and analytics tests."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient
from tests.conftest import (
    FakeProvider,
    ensure_seeded_for_tests,
    make_test_settings,
    reset_database_preserve_policies,
)

from voxguard.config import Settings
from voxguard.llm.groq_provider import GroqProvider
from voxguard.main import create_app
from voxguard.schemas.calls import TurnInput
from voxguard.schemas.common import AiCoverage, PolicyCategory, RuleType, Severity
from voxguard.services.ai_evaluator import evaluate_contextual_policies
from voxguard.services.pii import redact_transcript
from voxguard.services.policy_engine import PolicySpec
from voxguard.services.preprocessing import preprocess_turns
from voxguard.worker import drain_queue


@pytest.fixture(autouse=True)
def _clean_db() -> None:
    ensure_seeded_for_tests()
    reset_database_preserve_policies()


def test_a01_auth_and_production_config_guard() -> None:
    settings = make_test_settings()
    app = create_app(settings)
    ingest_h = {"X-API-Key": settings.INGEST_API_KEY.get_secret_value()}
    dash_h = {"X-API-Key": settings.DASHBOARD_API_KEY.get_secret_value()}

    with TestClient(app) as client:
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 200

        # Missing or wrong keys -> 401
        r_no_key = client.get("/api/v1/calls")
        assert r_no_key.status_code == 401
        assert "X-Request-ID" in r_no_key.headers
        assert r_no_key.json()["error"]["code"] == "UNAUTHORIZED"

        # Ingest key rejected on dashboard routes; dashboard key rejected on ingest routes
        assert client.get("/api/v1/calls", headers=ingest_h).status_code == 401
        assert client.post("/api/v1/calls", json={}, headers=dash_h).status_code == 401

    with pytest.raises(ValueError):
        Settings(APP_ENV="production", INGEST_API_KEY="change-me-ingest")


def test_a02_ingest_codes_and_batch_and_a03_keyset_pagination() -> None:
    settings = make_test_settings()
    app = create_app(settings)
    ingest_h = {"X-API-Key": settings.INGEST_API_KEY.get_secret_value()}
    dash_h = {"X-API-Key": settings.DASHBOARD_API_KEY.get_secret_value()}

    with TestClient(app) as client:
        base_payload = {
            "source_system": "api-test",
            "external_call_id": "api-001",
            "agent_id": "agent-a",
            "is_demo": True,
            "started_at": "2026-01-15T10:00:00Z",
            "turns": [
                {"speaker": "agent", "text": "This call may be recorded."},
                {"speaker": "customer", "text": "Thanks."},
            ],
        }
        r1 = client.post("/api/v1/calls", json=base_payload, headers=ingest_h)
        assert r1.status_code == 202
        assert r1.json()["duplicate"] is False

        r2 = client.post("/api/v1/calls", json=base_payload, headers=ingest_h)
        assert r2.status_code == 200
        assert r2.json()["duplicate"] is True

        conflict = {**base_payload, "turns": [{"speaker": "agent", "text": "Modified body."}]}
        assert client.post("/api/v1/calls", json=conflict, headers=ingest_h).status_code == 409

        # Batch with valid + invalid items
        batch_resp = client.post(
            "/api/v1/calls/batch",
            json={
                "items": [
                    {**base_payload, "external_call_id": "api-002", "started_at": "2026-01-15T10:01:00Z"},
                    {**base_payload, "external_call_id": "api-003", "turns": []},
                    {**base_payload, "external_call_id": "api-004", "started_at": "2026-01-15T10:02:00Z"},
                    {**base_payload, "external_call_id": "api-005", "started_at": "2026-01-15T10:03:00Z"},
                ]
            },
            headers=ingest_h,
        )
        assert batch_resp.status_code == 200
        res_items = batch_resp.json()["results"]
        assert [x["status"] for x in res_items] == [202, 422, 202, 202]

        # Keyset pagination stability even when a newer call is inserted mid-pagination
        page1 = client.get("/api/v1/calls?limit=2", headers=dash_h).json()
        assert len(page1["items"]) == 2
        assert page1["next_cursor"] is not None

        # Insert newer call at top
        client.post(
            "/api/v1/calls",
            json={**base_payload, "external_call_id": "api-006", "started_at": "2026-01-15T11:00:00Z"},
            headers=ingest_h,
        )
        page2 = client.get(f"/api/v1/calls?limit=10&cursor={page1['next_cursor']}", headers=dash_h).json()
        ids1 = {x["external_call_id"] for x in page1["items"]}
        ids2 = {x["external_call_id"] for x in page2["items"]}
        assert ids1.isdisjoint(ids2)
        assert ids1 | ids2 == {"api-001", "api-002", "api-004", "api-005"}


async def test_a04_policies_incidents_analytics_and_system() -> None:
    settings = make_test_settings()
    app = create_app(settings)
    ingest_h = {"X-API-Key": settings.INGEST_API_KEY.get_secret_value()}
    dash_h = {"X-API-Key": settings.DASHBOARD_API_KEY.get_secret_value()}

    with TestClient(app) as client:
        # Policy validate + create + new version + toggle
        val_resp = client.post(
            "/api/v1/policies/validate",
            json={
                "rule_type": "PATTERN_FORBIDDEN",
                "definition": {"speaker": "agent", "patterns": [r"\bcompetitor\s+x\b"], "case_insensitive": True},
                "sample_turns": [{"speaker": "agent", "text": "Avoid competitor x completely."}],
            },
            headers=dash_h,
        )
        assert val_resp.status_code == 200
        assert len(val_resp.json()["dry_run_matches"]) == 1

        p_create = client.post(
            "/api/v1/policies",
            json={
                "policy_key": "CUSTOM-COMP-99",
                "name": "No competitor mention",
                "category": "MISLEADING_FINANCIAL_CLAIM",
                "severity": "MEDIUM",
                "rule_type": "PATTERN_FORBIDDEN",
                "definition": {"speaker": "agent", "patterns": [r"\bcompetitor\s+x\b"], "case_insensitive": True},
            },
            headers=dash_h,
        )
        assert p_create.status_code == 201
        p_ver2 = client.post(
            "/api/v1/policies/CUSTOM-COMP-99/versions",
            json={
                "name": "No competitor mention v2",
                "category": "MISLEADING_FINANCIAL_CLAIM",
                "severity": "HIGH",
                "rule_type": "PATTERN_FORBIDDEN",
                "definition": {"speaker": "agent", "patterns": [r"\bcompetitor\s+x\b"], "case_insensitive": True},
            },
            headers=dash_h,
        )
        assert p_ver2.status_code == 201
        assert p_ver2.json()["version"] == 2

        # Submit 2 calls: 1 compliant, 1 critical guarantee -> opens incident
        c1 = client.post(
            "/api/v1/calls",
            json={
                "source_system": "suite",
                "external_call_id": "ana-clean",
                "agent_id": "agent-1",
                "started_at": "2026-01-15T10:00:00Z",
                "turns": [{"speaker": "agent", "text": "This call may be recorded. Hello."}],
            },
            headers=ingest_h,
        ).json()
        c2 = client.post(
            "/api/v1/calls",
            json={
                "source_system": "suite",
                "external_call_id": "ana-crit",
                "agent_id": "agent-2",
                "started_at": "2026-01-15T10:05:00Z",
                "turns": [
                    {"speaker": "agent", "text": "This call may be recorded."},
                    {"speaker": "agent", "text": "This plan is risk free."},
                ],
            },
            headers=ingest_h,
        ).json()

    await drain_queue(settings=settings, provider=FakeProvider(responses=['{"findings": []}']))

    with TestClient(app) as client:
        detail = client.get(f"/api/v1/calls/{c2['call_id']}", headers=dash_h).json()
        assert detail["current_analysis"]["ai_evaluation_status"] == "COMPLETED"
        inc_id = detail["open_incident_id"]
        assert inc_id is not None

        # Incident note + invalid transition + valid resolve + reopen
        note_resp = client.post(
            f"/api/v1/incidents/{inc_id}/notes",
            json={"note": "Escalated to compliance lead", "actor": "qa-lead"},
            headers=dash_h,
        )
        assert note_resp.status_code == 201

        # Resolving without resolution_notes -> 422
        assert (
            client.patch(
                f"/api/v1/incidents/{inc_id}",
                json={"status": "RESOLVED"},
                headers=dash_h,
            ).status_code
            == 422
        )
        res_ok = client.patch(
            f"/api/v1/incidents/{inc_id}",
            json={"status": "RESOLVED", "resolution_notes": "Agent coached."},
            headers=dash_h,
        )
        assert res_ok.status_code == 200
        assert res_ok.json()["incident"]["status"] == "RESOLVED"
        assert len(res_ok.json()["events"]) >= 3

        # RESOLVED -> INVESTIGATING directly is invalid (409)
        assert (
            client.patch(
                f"/api/v1/incidents/{inc_id}",
                json={"status": "INVESTIGATING"},
                headers=dash_h,
            ).status_code
            == 409
        )

        # Analytics verification on exact 2 calls (1 compliant, 1 non-compliant -> 0.50)
        summary = client.get("/api/v1/analytics/summary", headers=dash_h).json()
        assert summary["total_calls"] == 2
        assert summary["compliant_calls"] == 1
        assert summary["non_compliant_calls"] == 1
        assert summary["compliance_rate"] == 0.5
        assert summary["average_risk_score"] == 45.0

        assert client.get("/api/v1/analytics/timeseries?metric=calls&interval=day", headers=dash_h).status_code == 200
        assert client.get("/api/v1/analytics/by-category", headers=dash_h).status_code == 200
        assert client.get("/api/v1/analytics/risk-distribution", headers=dash_h).status_code == 200
        assert len(client.get("/api/v1/analytics/agents", headers=dash_h).json()) == 2
        csv_resp = client.get("/api/v1/analytics/export?format=csv", headers=dash_h)
        assert csv_resp.status_code == 200
        assert "ana-clean" in csv_resp.text and "ana-crit" in csv_resp.text

        sys_st = client.get("/api/v1/system/status", headers=dash_h).json()
        assert sys_st["database_connected"] is True
        inv = client.get("/api/v1/system/invariants", headers=dash_h).json()
        assert inv["all_passed"] is True
        logs = client.get(f"/api/v1/audit-logs?call_id={c1['call_id']}", headers=dash_h).json()
        assert len(logs["items"]) >= 3


@pytest.mark.live_llm
async def test_live_groq_implicit_guarantee() -> None:
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    model = os.environ.get("GROQ_MODEL", "").strip()
    if not api_key or not model:
        pytest.skip("GROQ_API_KEY / GROQ_MODEL not configured")

    import uuid

    provider = GroqProvider(api_key=api_key, model=model, timeout_seconds=20.0)
    transcript = redact_transcript(
        preprocess_turns(
            [
                TurnInput(speaker="agent", text="This call may be recorded."),
                TurnInput(
                    speaker="agent",
                    text="Honestly, nobody in your situation has ever lost money with us. Put everything in.",
                ),
            ]
        )
    )
    policy = PolicySpec(
        id=uuid.uuid4(),
        policy_key="AI-CTX-001",
        version=1,
        name="Implicit guarantees",
        description="",
        category=PolicyCategory.CONTEXT_DEPENDENT,
        severity=Severity.HIGH,
        rule_type=RuleType.AI_CONTEXTUAL,
        is_critical=False,
        definition={
            "instruction": "Identify agent statements that implicitly guarantee outcomes or claim zero loss.",
            "max_severity": "HIGH",
            "requires_evidence_quote": True,
        },
    )
    res = await evaluate_contextual_policies(transcript, [policy], provider)
    assert res.ai_coverage == AiCoverage.FULL
    assert len(res.violations) >= 1
