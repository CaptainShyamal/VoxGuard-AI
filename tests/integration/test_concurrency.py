"""Concurrency, worker crash recovery, and failure-rollback tests (C-01..C-05, F-01, F-02)."""

from __future__ import annotations

import asyncio
import multiprocessing
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from tests.conftest import (
    FakeProvider,
    ensure_seeded_for_tests,
    make_test_settings,
    reset_database_preserve_policies,
)

from voxguard.db.models import AuditLog, Call, CallAnalysis, ProcessingJob, Violation
from voxguard.db.session import SessionLocal
from voxguard.main import create_app
from voxguard.schemas.calls import CallSubmitRequest, TurnInput
from voxguard.services.ingestion import ingest_call
from voxguard.services.invariants import run_db_invariant_audit
from voxguard.worker import drain_queue, lease_next_job, process_leased_job, reap_expired_leases


@pytest.fixture(autouse=True)
def _clean_db() -> None:
    ensure_seeded_for_tests()
    reset_database_preserve_policies()


def _worker_proc_entry(db_url: str, slot: int) -> None:
    os.environ["DATABASE_URL"] = db_url
    settings = make_test_settings(DATABASE_URL=db_url, WORKER_CONCURRENCY=1)
    asyncio.run(
        drain_queue(
            settings=settings,
            provider=FakeProvider(responses=['{"findings": []}']),
            concurrency=1,
            worker_prefix=f"mp-{slot}",
        )
    )


def _crashing_worker_proc(db_url: str, ready_q: multiprocessing.Queue[str]) -> None:
    os.environ["DATABASE_URL"] = db_url
    with SessionLocal() as s:
        leased = lease_next_job(s, worker_id="crash-worker", lease_seconds=2)
    if leased is not None:
        ready_q.put(str(leased.job_id))
        time.sleep(30)


@pytest.mark.invariant
def test_c01_50_parallel_identical_posts() -> None:
    settings = make_test_settings()
    app = create_app(settings)
    headers = {"X-API-Key": settings.INGEST_API_KEY.get_secret_value()}
    payload = {
        "source_system": "conc-c01",
        "external_call_id": "conc-identical-001",
        "agent_id": "agent-c01",
        "started_at": "2026-01-15T10:00:00Z",
        "turns": [
            {"speaker": "agent", "text": "This call may be recorded."},
            {"speaker": "customer", "text": "Hello."},
        ],
    }

    def _post(_i: int) -> int:
        with TestClient(app) as client:
            return client.post("/api/v1/calls", json=payload, headers=headers).status_code

    with ThreadPoolExecutor(max_workers=20) as pool:
        statuses = list(pool.map(_post, range(50)))

    assert statuses.count(202) == 1
    assert statuses.count(200) == 49

    with SessionLocal() as s:
        assert s.execute(select(func.count(Call.id))).scalar_one() == 1
        assert s.execute(select(func.count(CallAnalysis.id))).scalar_one() == 1
        assert s.execute(select(func.count(ProcessingJob.id))).scalar_one() == 1


@pytest.mark.invariant
@pytest.mark.slow
def test_c02_500_distinct_parallel_posts() -> None:
    settings = make_test_settings()
    app = create_app(settings)
    headers = {"X-API-Key": settings.INGEST_API_KEY.get_secret_value()}

    def _post(idx: int) -> int:
        payload = {
            "source_system": "conc-c02",
            "external_call_id": f"conc-distinct-{idx:04d}",
            "agent_id": f"agent-{idx % 10}",
            "started_at": "2026-01-15T10:00:00Z",
            "turns": [
                {"speaker": "agent", "text": "This call may be recorded."},
                {"speaker": "customer", "text": f"Query {idx}"},
            ],
        }
        with TestClient(app) as client:
            return client.post("/api/v1/calls", json=payload, headers=headers).status_code

    with ThreadPoolExecutor(max_workers=24) as pool:
        statuses = list(pool.map(_post, range(500)))

    assert all(st == 202 for st in statuses), set(statuses)
    with SessionLocal() as s:
        assert s.execute(select(func.count(Call.id))).scalar_one() == 500
        assert s.execute(select(func.count(ProcessingJob.id))).scalar_one() == 500


@pytest.mark.invariant
@pytest.mark.slow
def test_c03_four_worker_processes_drain_queue() -> None:
    settings = make_test_settings()
    for i in range(120):
        req = CallSubmitRequest(
            source_system="conc-c03",
            external_call_id=f"mp-job-{i:04d}",
            agent_id="agent-mp",
            started_at=datetime(2026, 1, 15, 10, 0, tzinfo=UTC),
            turns=[
                TurnInput(speaker="agent", text="This call may be recorded."),
                TurnInput(speaker="agent", text="This plan is risk free." if i % 3 == 0 else "Standard terms apply."),
            ],
        )
        with SessionLocal() as s:
            ingest_call(s, req, settings=settings)

    ctx = multiprocessing.get_context("spawn")
    procs = [
        ctx.Process(target=_worker_proc_entry, args=(settings.sqlalchemy_database_url, slot))
        for slot in range(4)
    ]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=60)
        assert p.exitcode == 0

    with SessionLocal() as s:
        total = s.execute(select(func.count(CallAnalysis.id))).scalar_one()
        terminal = s.execute(
            select(func.count(CallAnalysis.id)).where(
                CallAnalysis.status.in_(["COMPLETED", "PARTIAL", "FAILED"])
            )
        ).scalar_one()
        assert total == 120
        assert terminal == 120
        checks = run_db_invariant_audit(s)
        assert all(c["passed"] for c in checks), checks


@pytest.mark.invariant
@pytest.mark.slow
async def test_c04_killed_worker_mid_job_recovers_cleanly() -> None:
    settings = make_test_settings()
    req = CallSubmitRequest(
        source_system="conc-c04",
        external_call_id="kill-mid-job-001",
        agent_id="agent-kill",
        started_at=datetime(2026, 1, 15, 10, 0, tzinfo=UTC),
        turns=[
            TurnInput(speaker="agent", text="This call may be recorded."),
            TurnInput(speaker="agent", text="We guarantee returns."),
        ],
    )
    with SessionLocal() as s:
        res = ingest_call(s, req, settings=settings)

    ctx = multiprocessing.get_context("spawn")
    q: multiprocessing.Queue[str] = ctx.Queue()
    proc = ctx.Process(target=_crashing_worker_proc, args=(settings.sqlalchemy_database_url, q))
    proc.start()
    leased_job_id = q.get(timeout=15)
    assert leased_job_id
    proc.kill()
    proc.join(timeout=5)

    # Wait for 2s lease to expire
    time.sleep(2.5)
    with SessionLocal() as s:
        reaped = reap_expired_leases(s)
        assert reaped == 1

    await drain_queue(settings=settings, provider=FakeProvider(responses=['{"findings": []}']))

    with SessionLocal() as s:
        analysis = s.execute(select(CallAnalysis).where(CallAnalysis.id == res.analysis_id)).scalar_one()
        assert analysis.status == "COMPLETED"
        assert analysis.verdict == "NON_COMPLIANT"
        assert all(c["passed"] for c in run_db_invariant_audit(s))


@pytest.mark.invariant
async def test_c05_concurrent_double_reprocess() -> None:
    settings = make_test_settings()
    app = create_app(settings)
    with SessionLocal() as s:
        res = ingest_call(
            s,
            CallSubmitRequest(
                source_system="conc-c05",
                external_call_id="reproc-race-001",
                agent_id="agent-1",
                started_at=datetime(2026, 1, 15, 10, 0, tzinfo=UTC),
                turns=[TurnInput(speaker="agent", text="This call may be recorded.")],
            ),
            settings=settings,
        )
    await drain_queue(settings=settings, provider=FakeProvider(responses=['{"findings": []}']))

    headers = {"X-API-Key": settings.DASHBOARD_API_KEY.get_secret_value()}

    def _reproc(_i: int) -> int:
        with TestClient(app) as client:
            return client.post(
                f"/api/v1/calls/{res.call_id}/reprocess",
                json={"reason": "Concurrent reprocess test"},
                headers=headers,
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(_reproc, range(2)))

    assert codes == [202, 409]


@pytest.mark.invariant
async def test_f01_db_error_at_finalise_rolls_back_and_f02_exhausts_attempts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = make_test_settings(JOB_MAX_ATTEMPTS=2)
    with SessionLocal() as s:
        res = ingest_call(
            s,
            CallSubmitRequest(
                source_system="fail-f01",
                external_call_id="fail-finalise-001",
                agent_id="agent-1",
                started_at=datetime(2026, 1, 15, 10, 0, tzinfo=UTC),
                turns=[
                    TurnInput(speaker="agent", text="This call may be recorded."),
                    TurnInput(speaker="agent", text="This product is risk free."),
                ],
            ),
            settings=settings,
        )

    import voxguard.worker as worker_mod

    def _boom(*_a: object, **_kw: object) -> None:
        raise RuntimeError("Simulated DB failure mid-finalise")

    monkeypatch.setattr(worker_mod, "upsert_incident_for_analysis", _boom)

    with SessionLocal() as s:
        leased1 = lease_next_job(s, worker_id="w-f01", lease_seconds=60)
        assert leased1 is not None
    await process_leased_job(
        leased1,
        worker_id="w-f01",
        settings=settings,
        provider=FakeProvider(responses=['{"findings": []}']),
    )

    with SessionLocal() as s:
        assert s.execute(select(func.count(Violation.id))).scalar_one() == 0
        analysis = s.execute(select(CallAnalysis).where(CallAnalysis.id == res.analysis_id)).scalar_one()
        assert analysis.status == "PENDING"

        # Force attempt=max_attempts and trigger second failure -> DEAD + FAILED (F-02)
        s.execute(text("UPDATE processing_jobs SET available_at = now()"))
        s.commit()

    with SessionLocal() as s:
        leased2 = lease_next_job(s, worker_id="w-f02", lease_seconds=60)
        assert leased2 is not None
    await process_leased_job(
        leased2,
        worker_id="w-f02",
        settings=settings,
        provider=FakeProvider(responses=['{"findings": []}']),
    )

    with SessionLocal() as s:
        job = s.execute(select(ProcessingJob).where(ProcessingJob.id == leased2.job_id)).scalar_one()
        analysis = s.execute(select(CallAnalysis).where(CallAnalysis.id == res.analysis_id)).scalar_one()
        assert job.status == "DEAD"
        assert analysis.status == "FAILED"
        assert analysis.verdict == "INCOMPLETE"
        assert analysis.risk_score is None
        audit_cnt = s.execute(
            select(func.count(AuditLog.id)).where(
                AuditLog.entity_id == res.analysis_id,
                AuditLog.event_type == "ANALYSIS_FAILED",
            )
        ).scalar_one()
        assert audit_cnt >= 1
