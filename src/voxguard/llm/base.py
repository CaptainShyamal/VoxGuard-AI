"""LLM provider interface and typed exception hierarchy.

Invariant I6: Providers accept ONLY RedactedTranscript instances.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from voxguard.services.pii import RedactedTranscript
from voxguard.services.policy_engine import PolicySpec


class LLMError(RuntimeError):
    """Base error for LLM provider failures."""


class LLMTimeoutError(LLMError):
    """Raised when provider call times out."""


class LLMUnavailableError(LLMError):
    """Raised when provider is unconfigured, disabled, or unreachable."""


class LLMRateLimitError(LLMError):
    """Raised when provider responds with HTTP 429 rate limiting."""

    def __init__(self, message: str, *, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class LLMResponseError(LLMError):
    """Raised when provider returns unusable response payloads."""


@dataclass(frozen=True)
class LLMRawResult:
    raw_text: str
    latency_ms: int
    provider: str
    model: str | None
    prompt_version: str


@runtime_checkable
class LLMProvider(Protocol):
    """Protocol implemented by GroqProvider, DisabledProvider, and test fakes."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str | None: ...

    @property
    def is_configured(self) -> bool: ...

    async def evaluate(
        self,
        transcript: RedactedTranscript,
        policies: Sequence[PolicySpec],
    ) -> LLMRawResult: ...

    async def health_check(self) -> tuple[str, str | None]: ...
