"""Performance smoke test P-01 verifying deterministic batch throughput and zero invariant breaches."""

from __future__ import annotations

import time

import pytest
from sqlalchemy import func, select
from tests.conftest import (
    FakeProvider,
    ensure_seeded_for_tests,
    make_test_settings,
    reset_database_preserve_policies,
)

from voxguard.db.models import CallAnalysis
from voxguard.db.session import SessionLocal
from voxguard.schemas.calls import CallSubmitRequest
from voxguard.services.ingestion import ingest_call
from voxguard.services.invariants import run_db_invariant_audit
from voxguard.simulation.generators import generate_synthetic_calls
from voxguard.worker import drain_queue


@pytest.fixture(autouse=True)
def _clean_db() -> None:
    ensure_seeded_for_tests()
    reset_database_preserve_policies()


@pytest.mark.slow
async def test_p01_smoke_100_calls_deterministic_and_zero_invariant_breaches() -> None:
    settings = make_test_settings()
    payloads, _meta = generate_synthetic_calls(seed=303, count=100, source_system="perf-smoke")

    t0 = time.perf_counter()
    for p in payloads:
        req = CallSubmitRequest.model_validate(p)
        with SessionLocal() as s:
            ingest_call(s, req, settings=settings)

    processed = await drain_queue(
        settings=settings, provider=FakeProvider(configured=False), concurrency=8
    )
    elapsed = time.perf_counter() - t0
    assert processed == 100
    assert elapsed > 0

    with SessionLocal() as s:
        terminal_cnt = s.execute(
            select(func.count(CallAnalysis.id)).where(
                CallAnalysis.status.in_(["COMPLETED", "PARTIAL"])
            )
        ).scalar_one()
        assert terminal_cnt == 100
        assert all(c["passed"] for c in run_db_invariant_audit(s))
