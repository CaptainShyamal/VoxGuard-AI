"""End-to-end demo script covering all 12 required scenarios through the real API."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx

from voxguard.simulation.generators import build_long_transcript_call

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate_samples import (
    _load_dotenv,
    evaluate_fixture_list,
    wait_for_api,
    wait_for_terminal_call,
)


def main() -> int:
    _load_dotenv()
    base_url = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000")
    ingest_key = os.environ.get("INGEST_API_KEY", "change-me-ingest")
    dash_key = os.environ.get("DASHBOARD_API_KEY", "change-me-dashboard")

    ingest_headers = {"X-API-Key": ingest_key}
    dash_headers = {"X-API-Key": dash_key}

    samples_raw = json.loads(Path("data/sample_calls.json").read_text(encoding="utf-8"))
    adv_raw = json.loads(Path("data/adversarial_calls.json").read_text(encoding="utf-8"))

    sample_calls = list(samples_raw["calls"])
    multi_call = next(c for c in adv_raw["calls"] if c["external_call_id"] == "adv-multi-001")
    long_payload = build_long_transcript_call(external_call_id="demo-long-001", turn_count=220, is_demo=True)
    long_fixture: dict[str, Any] = {
        **long_payload,
        "expected": {"verdict": "COMPLIANT", "violations": []},
    }
    demo_calls = [*sample_calls, multi_call, long_fixture]

    with httpx.Client(base_url=base_url, timeout=30.0) as client:
        wait_for_api(client)
        sys_resp = client.get("/api/v1/system/status", headers=dash_headers)
        sys_resp.raise_for_status()
        llm_status = sys_resp.json().get("llm_status")
        llm_active = llm_status == "healthy"
        ai_pol_resp = client.get("/api/v1/policies?rule_type=AI_CONTEXTUAL&enabled=true", headers=dash_headers)
        ai_pol_resp.raise_for_status()
        ai_policies_enabled = len(ai_pol_resp.json()) > 0
        print(f"=== VoxGuard AI Demo (LLM status: {llm_status}) ===")

        passed, failed = evaluate_fixture_list(
            client,
            demo_calls,
            ingest_headers=ingest_headers,
            dash_headers=dash_headers,
            llm_active=llm_active,
            ai_policies_enabled=ai_policies_enabled,
        )

        # Scenario 11: Empty/malformed transcript (expected 422, not stored)
        empty_item = adv_raw["invalid_inputs"][0]["payload"]
        empty_resp = client.post("/api/v1/calls", json=empty_item, headers=ingest_headers)
        empty_ok = empty_resp.status_code == 422
        print(
            f"{'adv-invalid-empty-001':<26} {'REJECTED':<10} {'422':<14} {'-':<6} {'-':<12} {'-':<28} "
            f"{'PASS' if empty_ok else f'FAIL (got {empty_resp.status_code})'}"
        )
        if empty_ok:
            passed += 1
        else:
            failed += 1

        # Scenario 12: Duplicate submission (expected 200 duplicate=True)
        clean_call = sample_calls[0]
        dup_payload = {
            "source_system": clean_call["source_system"],
            "external_call_id": clean_call["external_call_id"],
            "agent_id": clean_call["agent_id"],
            "is_demo": True,
            "started_at": clean_call["started_at"],
            "turns": clean_call["turns"],
        }
        dup_resp = client.post("/api/v1/calls", json=dup_payload, headers=ingest_headers)
        dup_ok = dup_resp.status_code == 200 and dup_resp.json().get("duplicate") is True
        if dup_ok:
            _ = wait_for_terminal_call(client, dup_resp.json()["call_id"], dash_headers)
            passed += 1
        else:
            failed += 1
        print(
            f"{'duplicate-sample-clean-001':<26} {'DUPLICATE':<10} {'200':<14} {'-':<6} {'-':<12} {'-':<28} "
            f"{'PASS' if dup_ok else f'FAIL (got {dup_resp.status_code})'}"
        )

        inv_resp = client.get("/api/v1/system/invariants", headers=dash_headers)
        inv_resp.raise_for_status()
        inv_data = inv_resp.json()
        inv_ok = bool(inv_data.get("all_passed"))

        summary = client.get("/api/v1/analytics/summary", headers=dash_headers).json()
        print("\n=== Live Analytics Summary ===")
        print(
            f"Total calls: {summary['total_calls']} | Compliant: {summary['compliant_calls']} | "
            f"Non-compliant: {summary['non_compliant_calls']} | Needs review: {summary['needs_review_calls']} | "
            f"Open incidents: {summary['open_incidents']}"
        )
        print(f"Invariants all_passed={inv_ok} | Demo checks: {passed} passed, {failed} failed")

        if failed > 0 or not inv_ok:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
