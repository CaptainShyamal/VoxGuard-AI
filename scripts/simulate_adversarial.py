"""Run adversarial fixture suite and conflict checks against the live API."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate_samples import _load_dotenv, evaluate_fixture_list, wait_for_api


def main() -> int:
    _load_dotenv()
    base_url = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000")
    ingest_key = os.environ.get("INGEST_API_KEY", "change-me-ingest")
    dash_key = os.environ.get("DASHBOARD_API_KEY", "change-me-dashboard")

    ingest_headers = {"X-API-Key": ingest_key}
    dash_headers = {"X-API-Key": dash_key}

    adv_raw = json.loads(Path("data/adversarial_calls.json").read_text(encoding="utf-8"))

    with httpx.Client(base_url=base_url, timeout=30.0) as client:
        wait_for_api(client)
        sys_resp = client.get("/api/v1/system/status", headers=dash_headers)
        sys_resp.raise_for_status()
        llm_status = sys_resp.json().get("llm_status")
        llm_active = llm_status == "healthy"
        ai_pol_resp = client.get("/api/v1/policies?rule_type=AI_CONTEXTUAL&enabled=true", headers=dash_headers)
        ai_pol_resp.raise_for_status()
        ai_policies_enabled = len(ai_pol_resp.json()) > 0

        passed, failed = evaluate_fixture_list(
            client,
            adv_raw["calls"],
            ingest_headers=ingest_headers,
            dash_headers=dash_headers,
            llm_active=llm_active,
            ai_policies_enabled=ai_policies_enabled,
        )

        for inv_case in adv_raw.get("invalid_inputs", []):
            resp = client.post("/api/v1/calls", json=inv_case["payload"], headers=ingest_headers)
            expected_status = int(inv_case["api_expect_status"])
            ok = resp.status_code == expected_status
            if ok:
                passed += 1
            else:
                failed += 1
            ext_id = inv_case["payload"]["external_call_id"]
            print(f"{ext_id:<26} {'REJECTED':<10} {resp.status_code:<14} expected={expected_status} {'PASS' if ok else 'FAIL'}")

        # Conflicting content hash test (409)
        base_call = adv_raw["calls"][0]
        conflict_payload = {
            "source_system": base_call["source_system"],
            "external_call_id": base_call["external_call_id"],
            "agent_id": base_call["agent_id"],
            "is_demo": True,
            "started_at": base_call["started_at"],
            "turns": [{"speaker": "agent", "text": "Altered transcript body to trigger 409 conflict."}],
        }
        conf_resp = client.post("/api/v1/calls", json=conflict_payload, headers=ingest_headers)
        conf_ok = conf_resp.status_code == 409
        if conf_ok:
            passed += 1
        else:
            failed += 1
        print(f"{'conflict-hash-check':<26} {'CONFLICT':<10} {conf_resp.status_code:<14} expected=409 {'PASS' if conf_ok else 'FAIL'}")

        inv_ok = bool(client.get("/api/v1/system/invariants", headers=dash_headers).json().get("all_passed"))
        print(f"\nAdversarial summary: {passed} passed, {failed} failed | invariants={inv_ok}")
        return 0 if (failed == 0 and inv_ok) else 1


if __name__ == "__main__":
    raise SystemExit(main())
