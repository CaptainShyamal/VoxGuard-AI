"""Disabled LLM provider used when GROQ_API_KEY is unset or LLM_PROVIDER=disabled."""

from __future__ import annotations

from collections.abc import Sequence

from voxguard.llm.base import LLMRawResult, LLMUnavailableError
from voxguard.services.pii import RedactedTranscript
from voxguard.services.policy_engine import PolicySpec


class DisabledProvider:
    """Explicit no-op provider that fails closed as UNAVAILABLE."""

    @property
    def provider_name(self) -> str:
        return "disabled"

    @property
    def model_name(self) -> str | None:
        return None

    @property
    def is_configured(self) -> bool:
        return False

    async def evaluate(
        self,
        transcript: RedactedTranscript,
        policies: Sequence[PolicySpec],
    ) -> LLMRawResult:
        if not isinstance(transcript, RedactedTranscript):
            raise TypeError("LLMProvider.evaluate requires a RedactedTranscript")
        raise LLMUnavailableError("LLM provider is disabled or GROQ_API_KEY/GROQ_MODEL is not configured")

    async def health_check(self) -> tuple[str, str | None]:
        return ("disabled", None)
