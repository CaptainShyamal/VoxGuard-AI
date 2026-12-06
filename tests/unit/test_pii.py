"""Unit tests U-04, U-05 for PII detection, checksums, token stability, and idempotence."""

from __future__ import annotations

import re

from voxguard.schemas.calls import TurnInput
from voxguard.services.pii import (
    detect_pii_in_text,
    is_valid_luhn,
    is_valid_verhoeff,
    redact_transcript,
    scan_for_unredacted_pii,
)
from voxguard.services.preprocessing import CanonicalTranscript, CanonicalTurn, preprocess_turns


def _make_verhoeff_aadhaar(prefix11: str) -> str:
    """Compute valid 12-digit Aadhaar using Verhoeff check digit for synthetic testing."""
    from voxguard.services.pii import _VERHOEFF_D, _VERHOEFF_P

    inv = (0, 4, 3, 2, 1, 5, 6, 7, 8, 9)
    c = 0
    for i, item in enumerate(reversed(prefix11)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[(i + 1) % 8][int(item)]]
    return prefix11 + str(inv[c])


def test_u04_luhn_and_verhoeff_validation() -> None:
    assert is_valid_luhn("4111111111111111") is True
    assert is_valid_luhn("4111111111111112") is False

    valid_aadhaar = _make_verhoeff_aadhaar("23456789012")
    invalid_aadhaar = valid_aadhaar[:-1] + str((int(valid_aadhaar[-1]) + 1) % 10)
    assert is_valid_verhoeff(valid_aadhaar) is True
    assert is_valid_verhoeff(invalid_aadhaar) is False

    # Invalid checksums must not be flagged
    assert [d.entity_type for d in detect_pii_in_text("Order ID 4111111111111112")] == []
    assert [d.entity_type for d in detect_pii_in_text(f"Ref {invalid_aadhaar}")] == []


def test_u04_corpus_precision_and_recall() -> None:
    valid_aadhaar = _make_verhoeff_aadhaar("34567890123")
    corpus: list[tuple[str, set[str]]] = [
        ("Card 4111 1111 1111 1111 on file", {"CARD_NUMBER"}),
        (f"My Aadhaar is {valid_aadhaar[:4]} {valid_aadhaar[4:8]} {valid_aadhaar[8:]}", {"AADHAAR"}),
        ("PAN is ABCDE1234F", {"PAN"}),
        ("IFSC code SBIN0001234", {"IFSC"}),
        ("Email me at alice.test@example.com", {"EMAIL"}),
        ("Call +91 9876543210 today", {"PHONE"}),
        ("Your OTP is 482913", {"OTP"}),
        ("Your CVV is 412", {"CVV"}),
        ("My password is secret99word", {"PASSWORD"}),
        ("DOB is 14/05/1992", {"DOB"}),
        ("Account number 123456789012", {"ACCOUNT_NUMBER"}),
        ("Spoken OTP is four eight two nine one three", {"OTP"}),
        ("Standard mutual fund rules apply with order 4111111111111112", set()),
    ]

    tp = fp = fn = 0
    for text, expected in corpus:
        detected = {d.entity_type for d in detect_pii_in_text(text)}
        tp += len(detected & expected)
        fp += len(detected - expected)
        fn += len(expected - detected)

    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    assert precision == 1.0, f"Unexpected false positives: fp={fp}"
    assert recall == 1.0, f"Missed corpus entities: fn={fn}"


def test_u05_idempotence_token_stability_and_custom_patterns() -> None:
    canonical = preprocess_turns(
        [
            TurnInput(speaker="agent", text="Card 4111 1111 1111 1111 and PAN ABCDE1234F."),
            TurnInput(speaker="customer", text="Yes card 4111111111111111 and PAN ABCDE1234F."),
        ]
    )
    first = redact_transcript(canonical)
    assert "[CARD_NUMBER_1]" in first.turns[0].text
    assert "[CARD_NUMBER_1]" in first.turns[1].text
    assert "[PAN_1]" in first.turns[0].text
    assert "[PAN_1]" in first.turns[1].text
    assert "4111" not in first.turns[0].text
    assert "ABCDE1234F" not in first.turns[0].text
    assert scan_for_unredacted_pii(first) == []

    # Idempotence: redact(redact(x)) == redact(x)
    re_canon = CanonicalTranscript(
        turns=tuple(CanonicalTurn(t.idx, t.speaker, t.text, t.offset_seconds) for t in first.turns),
        total_chars=sum(len(t.text) for t in first.turns),
    )
    second = redact_transcript(re_canon)
    assert [t.text for t in second.turns] == [t.text for t in first.turns]

    # Custom configurable pattern
    custom = redact_transcript(
        preprocess_turns([TurnInput(speaker="agent", text="Employee badge EMP-99421 issued.")]),
        extra_patterns=[("BADGE_ID", re.compile(r"\b(EMP-\d{5})\b"))],
    )
    assert "[BADGE_ID_1]" in custom.turns[0].text
