"""Unit tests U-01, U-02, U-03 for transcript preprocessing and limits."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest

from voxguard.schemas.calls import TurnInput
from voxguard.services.preprocessing import (
    PayloadTooLargeError,
    PreprocessingError,
    normalise_speaker,
    normalise_text,
    preprocess_turns,
    validate_started_at,
)


def test_u01_normalisation_idempotence_and_speakers() -> None:
    raw = "  \uff52\uff49\uff53\uff4b\u200b   \t  \uff46\uff52\uff45\uff45\x00  "
    once = normalise_text(raw)
    twice = normalise_text(once)
    assert once == "risk free"
    assert twice == once

    assert normalise_speaker("Agent") == "agent"
    assert normalise_speaker("  Advisor ") == "agent"
    assert normalise_speaker("VOICE_AGENT") == "agent"
    assert normalise_speaker("Caller") == "customer"
    assert normalise_speaker("IVR") == "system"

    with pytest.raises(PreprocessingError):
        normalise_speaker("unknown_entity")


def test_u02_reject_empty_and_no_agent_turns() -> None:
    with pytest.raises(PreprocessingError):
        preprocess_turns([])

    with pytest.raises(PreprocessingError):
        preprocess_turns([TurnInput(speaker="customer", text="Hello there")])

    with pytest.raises(PreprocessingError):
        preprocess_turns([TurnInput(speaker="agent", text="\u200b   \t")])


def test_u03_size_limits_and_budget() -> None:
    # At exact turn limit
    turns_ok = [TurnInput(speaker="agent" if i == 0 else "customer", text="ok") for i in range(10)]
    res = preprocess_turns(turns_ok, max_turns=10, max_chars=100)
    assert len(res.turns) == 10

    # Limit + 1 turns -> PayloadTooLargeError (413)
    turns_over = [TurnInput(speaker="agent", text="ok") for _ in range(11)]
    with pytest.raises(PayloadTooLargeError):
        preprocess_turns(turns_over, max_turns=10, max_chars=100)

    # Limit + 1 chars -> PayloadTooLargeError (413)
    with pytest.raises(PayloadTooLargeError):
        preprocess_turns([TurnInput(speaker="agent", text="x" * 101)], max_turns=10, max_chars=100)

    # Performance budget on 2,000 turns
    large = [TurnInput(speaker="agent" if i % 2 == 0 else "customer", text="Standard inquiry turn.") for i in range(2000)]
    t0 = time.perf_counter()
    res_large = preprocess_turns(large, max_turns=2000, max_chars=200_000)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert len(res_large.turns) == 2000
    assert elapsed_ms < 500.0


def test_started_at_validation() -> None:
    now = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
    assert validate_started_at(now, now=now) == now
    with pytest.raises(PreprocessingError):
        validate_started_at(datetime(2026, 1, 15, 12, 0))
    with pytest.raises(PreprocessingError):
        validate_started_at(now + timedelta(days=2), now=now)
