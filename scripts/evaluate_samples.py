"""Evaluate sample/adversarial fixture calls through the real HTTP API."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import httpx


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


def wait_for_api(client: httpx.Client, timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            resp = client.get("/health/ready")
            if resp.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError("API did not become ready in time")


def wait_for_terminal_call(
    client: httpx.Client,
    call_id: str,
    dash_headers: dict[str, str],
    timeout_s: float = 120.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/calls/{call_id}", headers=dash_headers)
        resp.raise_for_status()
        data = resp.json()
        cur = data.get("current_analysis")
        if cur and cur.get("status") in ("COMPLETED", "PARTIAL", "FAILED"):
            return data
        time.sleep(0.25)
    raise TimeoutError(f"Call {call_id} did not reach terminal state within {timeout_s}s")


def evaluate_fixture_list(
    client: httpx.Client,
    calls: list[dict[str, Any]],
    *,
    ingest_headers: dict[str, str],
    dash_headers: dict[str, str],
    llm_active: bool,
    ai_policies_enabled: bool = True,
) -> tuple[int, int]:
    submitted: list[tuple[dict[str, Any], str]] = []
    for item in calls:
        payload = {
            "source_system": item["source_system"],
            "external_call_id": item["external_call_id"],
            "agent_id": item["agent_id"],
            "is_demo": True,
            "started_at": item["started_at"],
            "turns": item["turns"],
        }
        if item.get("customer_ref") is not None:
            payload["customer_ref"] = item["customer_ref"]
        if item.get("duration_seconds") is not None:
            payload["duration_seconds"] = item["duration_seconds"]

        resp = client.post("/api/v1/calls", json=payload, headers=ingest_headers)
        if resp.status_code not in (200, 202):
            raise RuntimeError(
                f"Failed to submit {item['external_call_id']}: HTTP {resp.status_code} {resp.text}"
            )
        submitted.append((item, resp.json()["call_id"]))

    passed = 0
    failed = 0
    print(f"{'Call ID':<26} {'Status':<10} {'Verdict':<14} {'Score':<6} {'AI Eval':<12} {'Violations':<28} {'Check'}")
    print("-" * 112)

    for item, call_id in submitted:
        detail = wait_for_terminal_call(client, call_id, dash_headers)
        cur = detail["current_analysis"]
        actual_status = cur["status"]
        actual_verdict = cur["verdict"]
        actual_level = cur["risk_level"]
        actual_score = cur["risk_score"]
        ai_eval = cur["ai_evaluation_status"]
        actual_keys = sorted({v["policy_key"] for v in detail.get("violations", [])})

        expected = item.get("expected", {})
        ok = True
        reasons: list[str] = []

        if not llm_active and ai_policies_enabled:
            if expected.get("requires_llm") or expected.get("violations") == []:
                want_verdict = expected.get("deterministic_only_expected", "NEEDS_REVIEW")
                if actual_verdict != want_verdict:
                    ok = False
                    reasons.append(f"verdict {actual_verdict} != {want_verdict}")
            else:
                if "verdict" in expected and actual_verdict != expected["verdict"]:
                    ok = False
                    reasons.append(f"verdict {actual_verdict} != {expected['verdict']}")
                if "risk_level" in expected and actual_level != expected["risk_level"]:
                    ok = False
                    reasons.append(f"level {actual_level} != {expected['risk_level']}")
                for req_key in expected.get("violations", []):
                    if req_key not in actual_keys:
                        ok = False
                        reasons.append(f"missing {req_key}")
        else:
            if "verdict" in expected and actual_verdict != expected["verdict"]:
                ok = False
                reasons.append(f"verdict {actual_verdict} != {expected['verdict']}")
            if "risk_level" in expected and actual_level != expected["risk_level"]:
                ok = False
                reasons.append(f"level {actual_level} != {expected['risk_level']}")
            for req_key in expected.get("violations", []):
                if req_key not in actual_keys:
                    ok = False
                    reasons.append(f"missing {req_key}")
            if expected.get("violations") == [] and actual_keys:
                ok = False
                reasons.append(f"unexpected {actual_keys}")

        status_flag = "PASS" if ok else f"FAIL ({'; '.join(reasons)})"
        if ok:
            passed += 1
        else:
            failed += 1

        score_str = "-" if actual_score is None else str(actual_score)
        v_str = ",".join(actual_keys) if actual_keys else "-"
        print(
            f"{item['external_call_id']:<26} {actual_status:<10} {actual_verdict:<14} "
            f"{score_str:<6} {ai_eval:<12} {v_str:<28} {status_flag}"
        )

    return passed, failed


def main() -> int:
    _load_dotenv()
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "data/sample_calls.json")
    base_url = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000")
    ingest_key = os.environ.get("INGEST_API_KEY", "change-me-ingest")
    dash_key = os.environ.get("DASHBOARD_API_KEY", "change-me-dashboard")

    raw = json.loads(target.read_text(encoding="utf-8"))
    calls = raw.get("calls", [])

    with httpx.Client(base_url=base_url, timeout=30.0) as client:
        wait_for_api(client)
        sys_resp = client.get("/api/v1/system/status", headers={"X-API-Key": dash_key})
        sys_resp.raise_for_status()
        llm_status = sys_resp.json().get("llm_status")
        llm_active = llm_status == "healthy"
        ai_pol_resp = client.get("/api/v1/policies?rule_type=AI_CONTEXTUAL&enabled=true", headers={"X-API-Key": dash_key})
        ai_pol_resp.raise_for_status()
        ai_policies_enabled = len(ai_pol_resp.json()) > 0
        print(f"Target={target} | LLM status={llm_status} (active={llm_active}, ai_policies_enabled={ai_policies_enabled})")

        passed, failed = evaluate_fixture_list(
            client,
            calls,
            ingest_headers={"X-API-Key": ingest_key},
            dash_headers={"X-API-Key": dash_key},
            llm_active=llm_active,
            ai_policies_enabled=ai_policies_enabled,
        )

        inv_resp = client.get("/api/v1/system/invariants", headers={"X-API-Key": dash_key})
        inv_resp.raise_for_status()
        inv_ok = bool(inv_resp.json().get("all_passed"))
        print(f"\nSummary: {passed} passed, {failed} failed | System invariants passed={inv_ok}")
        if failed > 0 or not inv_ok:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
