"""Benchmark harness implementing docs/BENCHMARK_REPORT.md methodology."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import platform
import subprocess
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import psutil
from sqlalchemy import text

from voxguard.config import Settings, get_settings
from voxguard.db.session import SessionLocal
from voxguard.llm.base import LLMRawResult
from voxguard.services.pii import RedactedTranscript
from voxguard.services.policy_engine import PolicySpec
from voxguard.simulation.generators import generate_synthetic_calls
from voxguard.worker import run_worker_once


class _SimulatedDelayLLMProvider:
    """Benchmark-only simulated LLM provider for M-MOCK queue-drain latency testing."""

    def __init__(self, *, delay_ms: int = 250, max_concurrency: int = 8) -> None:
        self._delay_ms = max(1, delay_ms)
        self._sem = asyncio.Semaphore(max(1, max_concurrency))

    @property
    def provider_name(self) -> str:
        return "mock-llm"

    @property
    def model_name(self) -> str | None:
        return f"simulated-{self._delay_ms}ms"

    @property
    def is_configured(self) -> bool:
        return True

    async def evaluate(
        self,
        transcript: RedactedTranscript,
        policies: Sequence[PolicySpec],
    ) -> LLMRawResult:
        if not isinstance(transcript, RedactedTranscript):
            raise TypeError("LLMProvider.evaluate requires a RedactedTranscript")
        _ = len(policies)
        async with self._sem:
            await asyncio.sleep(self._delay_ms / 1000.0)
        return LLMRawResult(
            raw_text='{"findings": []}',
            latency_ms=self._delay_ms,
            provider=self.provider_name,
            model=self.model_name,
            prompt_version="benchmark-mock-v1",
        )

    async def health_check(self) -> tuple[str, str | None]:
        return ("available", self.model_name)


def _load_dotenv() -> None:
    env_path = Path(".env")
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def nearest_rank_percentile(values: list[float], pct: float) -> float | None:
    """Compute nearest-rank percentile on a list of numbers."""
    if not values:
        return None
    sorted_vals = sorted(values)
    rank = max(1, math.ceil((pct / 100.0) * len(sorted_vals)))
    return round(sorted_vals[min(rank - 1, len(sorted_vals) - 1)], 2)


def _git_sha() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], stderr=subprocess.DEVNULL)
        return out.decode("utf-8").strip()
    except Exception:
        return "unknown"


async def _wait_queue_drain(*, source_system: str, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        with SessionLocal() as session:
            pending = int(
                session.execute(
                    text(
                        """
                        SELECT COUNT(*)
                        FROM processing_jobs pj
                        JOIN calls c ON c.id = pj.call_id
                        WHERE c.source_system = :src
                          AND pj.status IN ('QUEUED', 'LEASED')
                        """
                    ),
                    {"src": source_system},
                ).scalar_one()
            )
            if pending == 0:
                return
        await asyncio.sleep(0.15)
    raise TimeoutError(f"Queue for source_system={source_system} did not drain within {timeout_s}s")


async def _run_single_benchmark(
    *,
    base_url: str,
    ingest_key: str,
    dash_key: str,
    calls_count: int,
    concurrency: int,
    arrival_rate: float | None,
    duplicate_ratio: float,
    seed: int,
    source_system: str,
    use_mock_worker: bool = False,
    mock_llm_ms: int = 250,
    worker_concurrency: int | None = None,
) -> dict[str, Any]:
    warmup_count = max(1, int(calls_count * 0.05))
    warmup_source = f"{source_system}-warmup"

    warmup_payloads, _ = generate_synthetic_calls(
        seed=seed + 99_991,
        count=warmup_count,
        source_system=warmup_source,
        is_demo=True,
        duplicate_ratio=0.0,
    )
    measured_payloads, gen_meta = generate_synthetic_calls(
        seed=seed,
        count=calls_count,
        source_system=source_system,
        is_demo=True,
        duplicate_ratio=duplicate_ratio,
    )

    ingest_headers = {"X-API-Key": ingest_key}
    dash_headers = {"X-API-Key": dash_key}

    stop_mock_workers = asyncio.Event()
    mock_worker_tasks: list[asyncio.Task[None]] = []
    if use_mock_worker:
        cfg: Settings = get_settings()
        if worker_concurrency is not None:
            cfg = cfg.model_copy(update={"WORKER_CONCURRENCY": worker_concurrency})
        mock_provider = _SimulatedDelayLLMProvider(
            delay_ms=mock_llm_ms,
            max_concurrency=cfg.LLM_MAX_CONCURRENCY,
        )

        async def _mock_slot(slot: int) -> None:
            wid = f"bench-mock-worker-{os.getpid()}-{slot}"
            while not stop_mock_workers.is_set():
                did = await run_worker_once(worker_id=wid, settings=cfg, provider=mock_provider)
                if not did:
                    try:
                        await asyncio.wait_for(stop_mock_workers.wait(), timeout=0.05)
                    except TimeoutError:
                        pass

        mock_worker_tasks = [
            asyncio.create_task(_mock_slot(i)) for i in range(max(1, cfg.WORKER_CONCURRENCY))
        ]

    try:
        limits = httpx.Limits(
            max_connections=max(32, concurrency * 2),
            max_keepalive_connections=concurrency,
        )
        async with httpx.AsyncClient(base_url=base_url, timeout=60.0, limits=limits) as client:
            status_resp = await client.get("/api/v1/system/status", headers=dash_headers)
            status_resp.raise_for_status()
            pre_status = status_resp.json()

            sem = asyncio.Semaphore(concurrency)

            async def _post_one(item: dict[str, Any]) -> tuple[int, str | None, float]:
                async with sem:
                    t0 = time.perf_counter()
                    try:
                        resp = await client.post("/api/v1/calls", json=item, headers=ingest_headers)
                        dt = (time.perf_counter() - t0) * 1000.0
                        call_id = resp.json().get("call_id") if resp.status_code in (200, 202) else None
                        return resp.status_code, call_id, dt
                    except Exception:
                        dt = (time.perf_counter() - t0) * 1000.0
                        return 0, None, dt

            await asyncio.gather(*(_post_one(p) for p in warmup_payloads))
            await _wait_queue_drain(source_system=warmup_source, timeout_s=180.0)

            peak_rss_mb = 0.0
            stop_mem = asyncio.Event()

            async def _sample_mem() -> None:
                nonlocal peak_rss_mb
                while not stop_mem.is_set():
                    total_rss = 0
                    for proc in psutil.process_iter(["cmdline", "memory_info"]):
                        try:
                            cmd = " ".join(proc.info.get("cmdline") or [])
                            if "voxguard" in cmd or "uvicorn" in cmd or proc.pid == os.getpid():
                                mi = proc.info.get("memory_info")
                                if mi:
                                    total_rss += mi.rss
                        except (psutil.NoSuchProcess, psutil.AccessDenied):
                            pass
                    peak_rss_mb = max(peak_rss_mb, total_rss / (1024 * 1024))
                    await asyncio.sleep(0.5)

            mem_task = asyncio.create_task(_sample_mem())

            t_start = time.perf_counter()
            if arrival_rate and arrival_rate > 0:
                tasks: list[asyncio.Task[tuple[int, str | None, float]]] = []
                interval = 1.0 / arrival_rate
                for idx, item in enumerate(measured_payloads):
                    target_t = t_start + idx * interval
                    delay = target_t - time.perf_counter()
                    if delay > 0:
                        await asyncio.sleep(delay)
                    tasks.append(asyncio.create_task(_post_one(item)))
                results = await asyncio.gather(*tasks)
            else:
                results = await asyncio.gather(*(_post_one(p) for p in measured_payloads))

            ingest_elapsed = time.perf_counter() - t_start

            await _wait_queue_drain(source_system=source_system, timeout_s=600.0)
            total_elapsed = time.perf_counter() - t_start

            stop_mem.set()
            await mem_task

            inv_resp = await client.get("/api/v1/system/invariants", headers=dash_headers)
            inv_resp.raise_for_status()
            invariants_data = inv_resp.json()
    finally:
        if mock_worker_tasks:
            stop_mock_workers.set()
            await asyncio.gather(*mock_worker_tasks, return_exceptions=True)

    api_latencies = [r[2] for r in results]
    accepted_202 = sum(1 for r in results if r[0] == 202)
    dup_200 = sum(1 for r in results if r[0] == 200)
    http_errors = sum(1 for r in results if r[0] not in (200, 202))
    call_ids = list({r[1] for r in results if r[1]})

    e2e_latencies: list[float] = []
    status_counts: dict[str, int] = {}
    if call_ids:
        with SessionLocal() as session:
            rows = session.execute(
                text(
                    """
                    SELECT
                        ca.status::text AS status,
                        EXTRACT(EPOCH FROM (ca.finished_at - ca.created_at)) * 1000.0 AS e2e_ms
                    FROM calls c
                    JOIN call_analyses ca ON ca.id = c.current_analysis_id
                    WHERE c.source_system = :source_system
                    """
                ),
                {"source_system": source_system},
            ).all()
            for r in rows:
                st = str(r[0])
                status_counts[st] = status_counts.get(st, 0) + 1
                if r[1] is not None:
                    e2e_latencies.append(float(r[1]))

    failed_or_nonterminal = sum(
        cnt for st, cnt in status_counts.items() if st in ("FAILED", "PENDING", "RUNNING")
    )
    total_distinct = max(1, len(call_ids))
    error_rate = round((failed_or_nonterminal + http_errors) / max(1, len(measured_payloads)), 4)

    return {
        "seed": seed,
        "database_source": pre_status.get("database_source"),
        "llm_provider": "mock-llm" if use_mock_worker else pre_status.get("llm_provider"),
        "llm_model": f"simulated-{mock_llm_ms}ms" if use_mock_worker else pre_status.get("llm_model"),
        "generator": gen_meta,
        "submitted": len(measured_payloads),
        "accepted_202": accepted_202,
        "duplicates_200": dup_200,
        "http_errors": http_errors,
        "distinct_calls": len(call_ids),
        "analysis_statuses": status_counts,
        "ingest_elapsed_s": round(ingest_elapsed, 3),
        "total_drain_elapsed_s": round(total_elapsed, 3),
        "ingest_throughput_cps": round(len(measured_payloads) / max(0.001, ingest_elapsed), 2),
        "e2e_throughput_cps": round(total_distinct / max(0.001, total_elapsed), 2),
        "api_latency_ms": {
            "avg": round(sum(api_latencies) / max(1, len(api_latencies)), 2),
            "p50": nearest_rank_percentile(api_latencies, 50),
            "p95": nearest_rank_percentile(api_latencies, 95),
            "p99": nearest_rank_percentile(api_latencies, 99),
            "max": round(max(api_latencies), 2) if api_latencies else None,
        },
        "e2e_latency_ms": {
            "avg": round(sum(e2e_latencies) / max(1, len(e2e_latencies)), 2) if e2e_latencies else None,
            "p50": nearest_rank_percentile(e2e_latencies, 50),
            "p95": nearest_rank_percentile(e2e_latencies, 95),
            "p99": nearest_rank_percentile(e2e_latencies, 99),
            "max": round(max(e2e_latencies), 2) if e2e_latencies else None,
        },
        "error_rate": error_rate,
        "peak_rss_mb": round(peak_rss_mb, 2),
        "invariants_passed": bool(invariants_data.get("all_passed")),
        "invariants": invariants_data.get("checks", []),
    }


def main() -> int:
    _load_dotenv()
    parser = argparse.ArgumentParser(description="VoxGuard AI Benchmark Runner")
    parser.add_argument("--calls", type=int, default=500)
    parser.add_argument(
        "--mode",
        choices=["deterministic", "mock-llm", "hosted-db", "live-llm"],
        default="deterministic",
    )
    parser.add_argument("--concurrency", type=int, default=16)
    parser.add_argument("--arrival-rate", type=float, default=None)
    parser.add_argument("--duplicate-ratio", type=float, default=0.0)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--mock-llm-ms", type=int, default=250)
    parser.add_argument("--worker-concurrency", type=int, default=None)
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    base_url = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000")
    ingest_key = os.environ.get("INGEST_API_KEY", "change-me-ingest")
    dash_key = os.environ.get("DASHBOARD_API_KEY", "change-me-dashboard")
    source_system = f"bench-{args.mode}-{int(time.time())}"

    result = asyncio.run(
        _run_single_benchmark(
            base_url=base_url,
            ingest_key=ingest_key,
            dash_key=dash_key,
            calls_count=args.calls,
            concurrency=args.concurrency,
            arrival_rate=args.arrival_rate,
            duplicate_ratio=args.duplicate_ratio,
            seed=args.seed,
            source_system=source_system,
            use_mock_worker=(args.mode == "mock-llm"),
            mock_llm_ms=args.mock_llm_ms,
            worker_concurrency=args.worker_concurrency,
        )
    )

    report = {
        "timestamp": datetime.now(UTC).isoformat(),
        "mode": args.mode,
        "daily_volume_math": {
            "daily_calls": 100_000,
            "uniform_avg_cps": round(100_000 / 86_400, 3),
            "business_hours_avg_cps": round(80_000 / 28_800, 2),
            "burst_design_target_cps": 15,
        },
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
            "ram_gb": round(psutil.virtual_memory().total / (1024**3), 2),
            "git_sha": _git_sha(),
            "concurrency": args.concurrency,
            "arrival_rate": args.arrival_rate,
            "duplicate_ratio": args.duplicate_ratio,
        },
        "result": result,
    }

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(json.dumps(report, indent=2))
    return 0 if result["invariants_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
