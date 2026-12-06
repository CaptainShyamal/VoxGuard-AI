"""Groq LLM provider implementation using structured JSON mode."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Sequence
from typing import Any, cast

import httpx
from groq import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncGroq,
    RateLimitError,
)

from voxguard.llm.base import (
    LLMRateLimitError,
    LLMRawResult,
    LLMResponseError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from voxguard.llm.prompts import PROMPT_VERSION, build_contextual_messages
from voxguard.services.pii import RedactedTranscript, scan_for_unredacted_pii
from voxguard.services.policy_engine import PolicySpec


class GroqProvider:
    """Groq API client enforcing RedactedTranscript input, concurrency limits, and timeouts."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float = 20.0,
        max_concurrency: int = 8,
    ) -> None:
        self._api_key = api_key.strip()
        self._model = model.strip()
        self._timeout_seconds = timeout_seconds
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self._client: AsyncGroq | None = (
            AsyncGroq(api_key=self._api_key, timeout=timeout_seconds, max_retries=0)
            if self._api_key and self._model
            else None
        )
        self._cached_health: tuple[float, tuple[str, str | None]] | None = None

    @property
    def provider_name(self) -> str:
        return "groq"

    @property
    def model_name(self) -> str | None:
        return self._model or None

    @property
    def is_configured(self) -> bool:
        return self._client is not None and bool(self._api_key) and bool(self._model)

    async def evaluate(
        self,
        transcript: RedactedTranscript,
        policies: Sequence[PolicySpec],
    ) -> LLMRawResult:
        if not isinstance(transcript, RedactedTranscript):
            raise TypeError("GroqProvider.evaluate requires a RedactedTranscript instance")
        if scan_for_unredacted_pii(transcript):
            raise ValueError("Unredacted PII detected at provider boundary")
        if not self.is_configured or self._client is None:
            raise LLMUnavailableError("Groq provider missing GROQ_API_KEY or GROQ_MODEL")

        messages = build_contextual_messages(transcript, policies)
        start = time.perf_counter()

        async with self._semaphore:
            try:
                response = await asyncio.wait_for(
                    self._client.chat.completions.create(
                        model=self._model,
                        temperature=0,
                        max_tokens=1500,
                        response_format=cast(Any, {"type": "json_object"}),
                        messages=cast(Any, messages),
                    ),
                    timeout=self._timeout_seconds + 2.0,
                )
            except (TimeoutError, APITimeoutError) as exc:
                raise LLMTimeoutError("Groq request timed out") from exc
            except RateLimitError as exc:
                raise LLMRateLimitError(
                    "Groq rate limit (429) exceeded",
                    retry_after_seconds=_extract_retry_after_seconds(exc),
                ) from exc
            except APIConnectionError as exc:
                raise LLMUnavailableError(f"Groq network error: {type(exc).__name__}") from exc
            except APIStatusError as exc:
                if exc.status_code == 429:
                    raise LLMRateLimitError(
                        "Groq rate limit (429) exceeded",
                        retry_after_seconds=_extract_retry_after_seconds(exc),
                    ) from exc
                if exc.status_code >= 500:
                    raise LLMUnavailableError(f"Groq upstream error HTTP {exc.status_code}") from exc
                raise LLMResponseError(f"Groq rejected request HTTP {exc.status_code}") from exc

        latency_ms = int((time.perf_counter() - start) * 1000)
        content = ""
        if response.choices and response.choices[0].message:
            content = response.choices[0].message.content or ""
        return LLMRawResult(
            raw_text=content,
            latency_ms=latency_ms,
            provider=self.provider_name,
            model=self._model,
            prompt_version=PROMPT_VERSION,
        )

    async def health_check(self) -> tuple[str, str | None]:
        """Perform lightweight cached model-endpoint check for /system/status."""
        if not self.is_configured:
            return ("unconfigured", self.model_name)

        now = time.monotonic()
        if self._cached_health is not None and (now - self._cached_health[0]) < 60.0:
            return self._cached_health[1]

        status: tuple[str, str | None]
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(
                    "https://api.groq.com/openai/v1/models",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                )
            if resp.status_code == 200:
                status = ("healthy", None)
            elif resp.status_code == 401:
                status = ("auth_error", "Groq API rejected configured key (401)")
            elif resp.status_code == 429:
                status = ("rate_limited", "Groq API returned 429 during health probe")
            else:
                status = ("degraded", f"Groq API probe returned HTTP {resp.status_code}")
        except Exception as exc:
            status = ("unreachable", f"Groq API probe failed: {type(exc).__name__}")

        self._cached_health = (now, status)
        return status


def _parse_duration_header(raw: str | None) -> float | None:
    if not raw:
        return None
    text = raw.strip().lower()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass
    total = 0.0
    matched = False
    for amount, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h)", text):
        matched = True
        val = float(amount)
        if unit == "ms":
            total += val / 1000.0
        elif unit == "s":
            total += val
        elif unit == "m":
            total += val * 60.0
        elif unit == "h":
            total += val * 3600.0
    return total if matched else None


def _extract_retry_after_seconds(exc: APIStatusError) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    for header_name in ("retry-after", "x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
        parsed = _parse_duration_header(headers.get(header_name))
        if parsed is not None and parsed > 0:
            return min(30.0, max(0.5, parsed))
    return None
