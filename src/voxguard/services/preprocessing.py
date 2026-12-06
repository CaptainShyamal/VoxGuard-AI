"""Transcript preprocessing, canonicalisation, and input validation."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from voxguard.schemas.calls import TurnInput

SPEAKER_ALIASES: dict[str, str] = {
    "agent": "agent",
    "advisor": "agent",
    "representative": "agent",
    "rep": "agent",
    "bot": "agent",
    "ai": "agent",
    "ai_agent": "agent",
    "voice_agent": "agent",
    "assistant": "agent",
    "operator": "agent",
    "customer": "customer",
    "caller": "customer",
    "user": "customer",
    "client": "customer",
    "consumer": "customer",
    "borrower": "customer",
    "system": "system",
    "ivr": "system",
    "recording": "system",
    "announcement": "system",
}


class PreprocessingError(ValueError):
    """Raised when transcript payload fails semantic validation (HTTP 422)."""

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field


class PayloadTooLargeError(ValueError):
    """Raised when transcript size exceeds configured limits (HTTP 413)."""

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field


@dataclass(frozen=True)
class CanonicalTurn:
    idx: int
    speaker: str
    text: str
    offset_seconds: int | None = None


@dataclass(frozen=True)
class CanonicalTranscript:
    turns: tuple[CanonicalTurn, ...]
    total_chars: int


def normalise_text(text: str) -> str:
    """Apply NFKC normalisation, strip control/format chars, and collapse whitespace.

    Idempotent: normalise_text(normalise_text(s)) == normalise_text(s).
    """
    nfkc = unicodedata.normalize("NFKC", text)
    cleaned_chars: list[str] = []
    for ch in nfkc:
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Cc"):
            # Preserve ASCII whitespace as spaces; drop invisible format/control chars.
            if ch in ("\n", "\r", "\t"):
                cleaned_chars.append(" ")
            continue
        cleaned_chars.append(ch)
    collapsed = " ".join("".join(cleaned_chars).split())
    return collapsed


def normalise_speaker(raw_speaker: str) -> str:
    """Map raw speaker label to canonical 'agent', 'customer', or 'system'."""
    key = normalise_text(raw_speaker).lower().replace(" ", "_")
    canonical = SPEAKER_ALIASES.get(key)
    if canonical is None:
        raise PreprocessingError(
            f"Unknown speaker label '{raw_speaker}'. Allowed roles: agent, customer, system.",
            field="turns.speaker",
        )
    return canonical


def validate_started_at(started_at: datetime, now: datetime | None = None) -> datetime:
    """Validate started_at is timezone-aware and not further than 1 day in the future."""
    if started_at.tzinfo is None or started_at.utcoffset() is None:
        raise PreprocessingError(
            "started_at must include an explicit timezone offset (e.g. 'Z' or '+00:00').",
            field="started_at",
        )
    ref_now = now or datetime.now(UTC)
    if started_at.astimezone(UTC) > ref_now + timedelta(days=1):
        raise PreprocessingError(
            "started_at cannot be more than 1 day in the future.",
            field="started_at",
        )
    return started_at.astimezone(UTC)


def preprocess_turns(
    turns: Sequence[TurnInput],
    *,
    max_turns: int = 2000,
    max_chars: int = 200_000,
) -> CanonicalTranscript:
    """Validate and canonicalise raw transcript turns."""
    if not turns:
        raise PreprocessingError("Transcript must contain at least one turn.", field="turns")
    if len(turns) > max_turns:
        raise PayloadTooLargeError(
            f"Transcript turn count ({len(turns)}) exceeds limit of {max_turns}.",
            field="turns",
        )

    canonical_turns: list[CanonicalTurn] = []
    total_chars = 0
    has_agent_turn = False

    for idx, turn in enumerate(turns):
        speaker = normalise_speaker(turn.speaker)
        if speaker == "agent":
            has_agent_turn = True

        clean_text = normalise_text(turn.text)
        if not clean_text:
            raise PreprocessingError(
                f"Turn {idx} text is empty after normalisation.",
                field=f"turns[{idx}].text",
            )

        total_chars += len(clean_text)
        if total_chars > max_chars:
            raise PayloadTooLargeError(
                f"Transcript total characters exceed limit of {max_chars}.",
                field="turns",
            )

        canonical_turns.append(
            CanonicalTurn(
                idx=idx,
                speaker=speaker,
                text=clean_text,
                offset_seconds=turn.offset_seconds,
            )
        )

    if not has_agent_turn:
        raise PreprocessingError(
            "Transcript must contain at least one agent turn.",
            field="turns",
        )

    return CanonicalTranscript(turns=tuple(canonical_turns), total_chars=total_chars)
