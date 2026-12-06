"""End-to-end sample evaluation (E-01) and out-of-sample generalisation (G-01) tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select
from tests.conftest import (
    FakeProvider,
    ensure_seeded_for_tests,
    make_test_settings,
    reset_database_preserve_policies,
)

from voxguard.db.models import CallAnalysis, Violation
from voxguard.db.session import SessionLocal
from voxguard.schemas.calls import CallSubmitRequest
from voxguard.services.ingestion import ingest_call, request_reprocess
from voxguard.services.invariants import run_db_invariant_audit
from voxguard.simulation.generators import build_long_transcript_call, generate_out_of_sample_calls
from voxguard.worker import drain_queue


@pytest.fixture(autouse=True)
def _clean_db() -> None:
    ensure_seeded_for_tests()
    reset_database_preserve_policies()


async def test_e01_sample_and_adversarial_fixtures_deterministic_and_simulated_llm() -> None:
    settings = make_test_settings()
    samples = json.loads(Path("data/sample_calls.json").read_text(encoding="utf-8"))
    adv = json.loads(Path("data/adversarial_calls.json").read_text(encoding="utf-8"))

    all_calls = samples["calls"] + adv["calls"] + [
        {
            **build_long_transcript_call(turn_count=200),
            "expected": {"verdict": "COMPLIANT", "violations": []},
        }
    ]

    submitted: list[tuple[dict, object]] = []
    for item in all_calls:
        req = CallSubmitRequest(
            source_system=item["source_system"],
            external_call_id=item["external_call_id"],
            agent_id=item["agent_id"],
            is_demo=True,
            started_at=item["started_at"],
            turns=item["turns"],
        )
        with SessionLocal() as s:
            res = ingest_call(s, req, settings=settings)
        submitted.append((item, res.call_id))

    # 1. Deterministic-only mode with AI policies enabled:
    #    - calls with no deterministic violation must be PARTIAL / NEEDS_REVIEW (never COMPLIANT!)
    #    - calls with deterministic violations must be PARTIAL / NON_COMPLIANT
    await drain_queue(settings=settings, provider=FakeProvider(configured=False))

    with SessionLocal() as s:
        for item, call_id in submitted:
            analysis = s.execute(
                select(CallAnalysis).where(CallAnalysis.call_id == call_id)
            ).scalar_one()
            expected = item["expected"]
            assert analysis.status == "PARTIAL", item["external_call_id"]
            if expected.get("requires_llm") or expected["violations"] == []:
                assert analysis.verdict == "NEEDS_REVIEW", item["external_call_id"]
            else:
                assert analysis.verdict == expected["verdict"], item["external_call_id"]
                if "risk_level" in expected:
                    assert analysis.risk_level == expected["risk_level"]
        assert all(c["passed"] for c in run_db_invariant_audit(s))

    # 2. Reprocess all calls with FakeProvider healthy (empty findings for non-contextual calls):
    #    now clean calls become COMPLETED / COMPLIANT!
    for _item, call_id in submitted:
        with SessionLocal() as s:
            request_reprocess(s, call_id=call_id, reason="Run with simulated LLM", settings=settings)

    await drain_queue(settings=settings, provider=FakeProvider(responses=['{"findings": []}']))

    with SessionLocal() as s:
        for item, call_id in submitted:
            analysis = s.execute(
                select(CallAnalysis)
                .where(CallAnalysis.call_id == call_id, CallAnalysis.analysis_version == 2)
            ).scalar_one()
            viols = (
                s.execute(select(Violation).where(Violation.analysis_id == analysis.id))
                .scalars()
                .all()
            )
            expected = item["expected"]
            assert analysis.status == "COMPLETED", item["external_call_id"]
            if not expected.get("requires_llm"):
                assert analysis.verdict == expected["verdict"], item["external_call_id"]
                if expected["violations"] == []:
                    assert viols == []
        assert all(c["passed"] for c in run_db_invariant_audit(s))


async def test_g01_out_of_sample_generalisation_precision_and_recall() -> None:
    settings = make_test_settings()
    oos_cases = generate_out_of_sample_calls(seed=999, count=40)

    call_map: list[tuple[object, object]] = []
    for case in oos_cases:
        req = CallSubmitRequest.model_validate(case.payload)
        with SessionLocal() as s:
            res = ingest_call(s, req, settings=settings)
        call_map.append((case, res.call_id))

    await drain_queue(settings=settings, provider=FakeProvider(responses=['{"findings": []}']))

    tp = fp = fn = 0
    with SessionLocal() as s:
        for case, call_id in call_map:
            analysis = s.execute(
                select(CallAnalysis).where(CallAnalysis.call_id == call_id)
            ).scalar_one()
            actual_cats = set(
                s.execute(
                    select(Violation.category).where(Violation.analysis_id == analysis.id)
                )
                .scalars()
                .all()
            )
            expected_cats = set(case.expected_categories)
            tp += len(actual_cats & expected_cats)
            fp += len(actual_cats - expected_cats)
            fn += len(expected_cats - actual_cats)
            assert analysis.verdict == case.expected_verdict

    precision = tp / (tp + fp)
    recall = tp / (tp + fn)
    assert precision == 1.0
    assert recall == 1.0
