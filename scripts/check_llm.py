"""Verify Groq API connectivity, list available models, and test structured JSON output.

Never logs or prints the API key.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

PREFERRED_CHAT_MODELS = [
    "llama-3.3-70b-versatile",
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "llama-3.1-8b-instant",
    "qwen/qwen3-32b",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
]

EXCLUDED_SUBSTRINGS = (
    "whisper",
    "tts",
    "guard",
    "safeguard",
    "compound",
    "orpheus",
)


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


def _pick_model(available_ids: list[str], configured: str) -> str:
    if configured:
        if configured not in available_ids:
            raise RuntimeError(
                f"Configured GROQ_MODEL '{configured}' is not in the account's available models."
            )
        return configured

    for candidate in PREFERRED_CHAT_MODELS:
        if candidate in available_ids:
            return candidate

    for model_id in available_ids:
        lowered = model_id.lower()
        if not any(bad in lowered for bad in EXCLUDED_SUBSTRINGS):
            return model_id

    raise RuntimeError("No general-purpose chat model found in Groq model listing.")


def main() -> int:
    _load_dotenv()
    parser = argparse.ArgumentParser(description="Verify Groq API models and JSON output")
    parser.add_argument("--model", default="", help="Override GROQ_MODEL to test")
    args = parser.parse_args()

    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        print("[GROQ] FAILED: GROQ_API_KEY is not set.", file=sys.stderr)
        return 1

    from groq import Groq

    client = Groq(api_key=api_key, timeout=20.0)
    try:
        models_resp = client.models.list()
    except Exception as exc:
        print(f"[GROQ] FAILED to list models ({type(exc).__name__}).", file=sys.stderr)
        return 1

    available_ids = sorted(m.id for m in models_resp.data if getattr(m, "id", None))
    print(f"[GROQ] Available models ({len(available_ids)}):")
    for mid in available_ids:
        print(f"  - {mid}")

    configured = (args.model or os.environ.get("GROQ_MODEL", "")).strip()
    try:
        chosen = _pick_model(available_ids, configured)
    except Exception as exc:
        print(f"[GROQ] FAILED: {exc}", file=sys.stderr)
        return 1

    print(f"[GROQ] Testing structured JSON output with model: {chosen}")
    try:
        completion = client.chat.completions.create(
            model=chosen,
            temperature=0,
            max_tokens=120,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": 'Respond ONLY with valid JSON matching {"ok": true, "findings": []}.',
                },
                {
                    "role": "user",
                    "content": "Return the status JSON object.",
                },
            ],
        )
        content = completion.choices[0].message.content or ""
        parsed = json.loads(content)
        if not isinstance(parsed, dict) or parsed.get("ok") is not True:
            raise ValueError(f"Unexpected JSON payload keys: {list(parsed.keys()) if isinstance(parsed, dict) else type(parsed)}")
        print(f"[GROQ] OK: model '{chosen}' returned valid structured JSON.")
        return 0
    except Exception as exc:
        print(f"[GROQ] FAILED structured JSON check on '{chosen}' ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
