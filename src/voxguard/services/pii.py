"""PII detection, typed-token redaction, and LLM egress guard.

Invariant I6: Raw PII is redacted at ingestion. Only RedactedTranscript instances
constructed by this module may pass to an LLM provider, and the egress guard
re-scans outbound turns before transmission.

Limitation: Pattern- and checksum-based detection is best-effort (recall < 100%).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from voxguard.services.preprocessing import CanonicalTranscript

# Verhoeff tables for 12-digit Aadhaar checksum validation.
_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)

SPOKEN_DIGITS: dict[str, str] = {
    "zero": "0",
    "oh": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
}

_SPOKEN_WORD_GROUP = r"(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)"
_SPOKEN_SEQUENCE_RE = re.compile(
    rf"\b{_SPOKEN_WORD_GROUP}(?:[\s,-]+{_SPOKEN_WORD_GROUP}){{3,18}}\b",
    re.IGNORECASE,
)

# Priority order resolves overlapping spans (higher priority wins).
ENTITY_PRIORITY: dict[str, int] = {
    "CARD_NUMBER": 100,
    "AADHAAR": 95,
    "PAN": 90,
    "IFSC": 88,
    "EMAIL": 85,
    "PASSWORD": 82,
    "OTP": 80,
    "CVV": 78,
    "DOB": 75,
    "ACCOUNT_NUMBER": 70,
    "PHONE": 60,
}

_RE_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_RE_AADHAAR = re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)")
_RE_PAN = re.compile(r"\b[A-Za-z]{5}\d{4}[A-Za-z]\b")
_RE_IFSC = re.compile(r"\b[A-Za-z]{4}0[A-Za-z0-9]{6}\b")
_RE_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_RE_OTP = re.compile(
    r"\b(?:otp|one[- ]time[- ]pass(?:word|code)|verification code|auth(?:entication)? code)\s*(?:is|:|=|-)?\s*(\d{4,8})\b",
    re.IGNORECASE,
)
_RE_CVV = re.compile(
    r"\b(?:cvv|cvc|card verification(?: value| code)?)\s*(?:is|:|=|-)?\s*(\d{3,4})\b",
    re.IGNORECASE,
)
_RE_PASSWORD = re.compile(
    r"\b(?:password|passcode|secret pin|mpin|tpin)\s*(?:is|:|=)\s*([^\s,.;!?\"']{3,64})",
    re.IGNORECASE,
)
_RE_DOB = re.compile(
    r"\b(?:dob|date of birth|birth date|born on)\s*(?:is|:|=)?\s*"
    r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+\d{1,2},?\s+\d{4})\b",
    re.IGNORECASE,
)
_RE_ACCOUNT = re.compile(
    r"\b(?:account|a/c|acct)\s*(?:number|no\.?|num|#)?\s*(?:is|:|=)?\s*(\d{8,18})\b",
    re.IGNORECASE,
)
_RE_PHONE = re.compile(
    r"(?<!\d)(?:(?:\+91[- ]?|0)?[6-9]\d{9}|(?:\+\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4})(?!\d)"
)


def is_valid_luhn(digits: str) -> bool:
    """Return True if digit string satisfies the Luhn checksum."""
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    if len(set(digits)) == 1 and digits[0] == "0":
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def is_valid_verhoeff(digits: str) -> bool:
    """Return True if 12-digit string satisfies the Verhoeff checksum (Aadhaar)."""
    if not digits.isdigit() or len(digits) != 12 or digits[0] in ("0", "1"):
        return False
    c = 0
    for i, item in enumerate(reversed(digits)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(item)]]
    return c == 0


@dataclass(frozen=True)
class PiiDetection:
    entity_type: str
    start: int
    end: int
    norm_value: str


@dataclass(frozen=True)
class PiiTokenSpan:
    entity_type: str
    token: str
    turn_index: int
    start: int
    end: int


@dataclass(frozen=True)
class PiiSummary:
    total_redactions: int = 0
    counts: dict[str, int] = field(default_factory=dict)
    spans: tuple[PiiTokenSpan, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "total_redactions": self.total_redactions,
            "counts": dict(self.counts),
            "spans": [
                {
                    "entity_type": s.entity_type,
                    "token": s.token,
                    "turn_index": s.turn_index,
                    "start": s.start,
                    "end": s.end,
                }
                for s in self.spans
            ],
        }


@dataclass(frozen=True)
class RedactedTurn:
    idx: int
    speaker: str
    text: str
    offset_seconds: int | None = None


@dataclass(frozen=True)
class RedactedTranscript:
    """Typed wrapper guaranteeing ingestion-time PII redaction (Invariant I6)."""

    turns: tuple[RedactedTurn, ...]
    pii_summary: PiiSummary
    _redacted_by_service: bool = field(default=True, repr=False)


def _detect_spoken_sequences(text: str) -> list[PiiDetection]:
    detections: list[PiiDetection] = []
    for match in _SPOKEN_SEQUENCE_RE.finditer(text):
        words = re.split(r"[\s,-]+", match.group(0).strip().lower())
        digits = "".join(SPOKEN_DIGITS[w] for w in words if w in SPOKEN_DIGITS)
        if not digits:
            continue
        prefix = text[max(0, match.start() - 32) : match.start()].lower()
        if is_valid_luhn(digits):
            detections.append(PiiDetection("CARD_NUMBER", match.start(), match.end(), digits))
        elif is_valid_verhoeff(digits):
            detections.append(PiiDetection("AADHAAR", match.start(), match.end(), digits))
        elif re.search(r"(?:otp|verification code|one[- ]time)\s*(?:is|:|=)?\s*$", prefix) and 4 <= len(digits) <= 8:
            detections.append(PiiDetection("OTP", match.start(), match.end(), digits))
        elif re.search(r"(?:cvv|cvc)\s*(?:is|:|=)?\s*$", prefix) and 3 <= len(digits) <= 4:
            detections.append(PiiDetection("CVV", match.start(), match.end(), digits))
        elif len(digits) == 10 and digits[0] in "6789":
            detections.append(PiiDetection("PHONE", match.start(), match.end(), digits))
        elif re.search(r"(?:account|a/c|acct)\s*(?:number|no\.?)?\s*(?:is|:|=)?\s*$", prefix) and 8 <= len(digits) <= 18:
            detections.append(PiiDetection("ACCOUNT_NUMBER", match.start(), match.end(), digits))
    return detections


def detect_pii_in_text(
    text: str,
    extra_patterns: Sequence[tuple[str, re.Pattern[str]]] = (),
) -> list[PiiDetection]:
    """Detect non-overlapping PII spans in a single text string."""
    candidates: list[PiiDetection] = []

    for match in _RE_CARD.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if is_valid_luhn(digits):
            candidates.append(PiiDetection("CARD_NUMBER", match.start(), match.end(), digits))

    for match in _RE_AADHAAR.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if is_valid_verhoeff(digits):
            candidates.append(PiiDetection("AADHAAR", match.start(), match.end(), digits))

    for match in _RE_PAN.finditer(text):
        candidates.append(PiiDetection("PAN", match.start(), match.end(), match.group(0).upper()))

    for match in _RE_IFSC.finditer(text):
        candidates.append(PiiDetection("IFSC", match.start(), match.end(), match.group(0).upper()))

    for match in _RE_EMAIL.finditer(text):
        candidates.append(PiiDetection("EMAIL", match.start(), match.end(), match.group(0).lower()))

    for match in _RE_OTP.finditer(text):
        candidates.append(PiiDetection("OTP", match.start(1), match.end(1), match.group(1)))

    for match in _RE_CVV.finditer(text):
        candidates.append(PiiDetection("CVV", match.start(1), match.end(1), match.group(1)))

    for match in _RE_PASSWORD.finditer(text):
        val = match.group(1)
        if not val.startswith("["):
            candidates.append(PiiDetection("PASSWORD", match.start(1), match.end(1), val))

    for match in _RE_DOB.finditer(text):
        candidates.append(PiiDetection("DOB", match.start(1), match.end(1), match.group(1).lower()))

    for match in _RE_ACCOUNT.finditer(text):
        candidates.append(PiiDetection("ACCOUNT_NUMBER", match.start(1), match.end(1), match.group(1)))

    for match in _RE_PHONE.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if len(digits) > 10 and digits.startswith("91"):
            digits = digits[-10:]
        candidates.append(PiiDetection("PHONE", match.start(), match.end(), digits))

    candidates.extend(_detect_spoken_sequences(text))

    for entity_type, pattern in extra_patterns:
        for match in pattern.finditer(text):
            start, end = (match.start(1), match.end(1)) if match.lastindex else (match.start(), match.end())
            if end > start:
                candidates.append(PiiDetection(entity_type.upper(), start, end, text[start:end]))

    # Resolve overlaps deterministically: higher priority, then longer span, then earlier start.
    candidates.sort(
        key=lambda d: (
            -ENTITY_PRIORITY.get(d.entity_type, 50),
            -(d.end - d.start),
            d.start,
        )
    )
    selected: list[PiiDetection] = []
    for cand in candidates:
        if any(not (cand.end <= s.start or cand.start >= s.end) for s in selected):
            continue
        selected.append(cand)
    selected.sort(key=lambda d: d.start)
    return selected


def redact_transcript(
    transcript: CanonicalTranscript,
    extra_patterns: Sequence[tuple[str, re.Pattern[str]]] = (),
) -> RedactedTranscript:
    """Redact PII from canonical turns with per-call stable typed tokens."""
    token_map: dict[tuple[str, str], str] = {}
    type_counters: dict[str, int] = {}
    counts: dict[str, int] = {}
    all_spans: list[PiiTokenSpan] = []
    redacted_turns: list[RedactedTurn] = []

    for turn in transcript.turns:
        detections = detect_pii_in_text(turn.text, extra_patterns=extra_patterns)
        if not detections:
            redacted_turns.append(
                RedactedTurn(
                    idx=turn.idx,
                    speaker=turn.speaker,
                    text=turn.text,
                    offset_seconds=turn.offset_seconds,
                )
            )
            continue

        out_parts: list[str] = []
        cursor = 0
        out_len = 0
        for det in detections:
            prefix = turn.text[cursor : det.start]
            out_parts.append(prefix)
            out_len += len(prefix)

            key = (det.entity_type, det.norm_value)
            token = token_map.get(key)
            if token is None:
                idx = type_counters.get(det.entity_type, 0) + 1
                type_counters[det.entity_type] = idx
                token = f"[{det.entity_type}_{idx}]"
                token_map[key] = token

            token_start = out_len
            out_parts.append(token)
            out_len += len(token)
            token_end = out_len
            cursor = det.end

            counts[det.entity_type] = counts.get(det.entity_type, 0) + 1
            all_spans.append(
                PiiTokenSpan(
                    entity_type=det.entity_type,
                    token=token,
                    turn_index=turn.idx,
                    start=token_start,
                    end=token_end,
                )
            )

        out_parts.append(turn.text[cursor:])
        redacted_turns.append(
            RedactedTurn(
                idx=turn.idx,
                speaker=turn.speaker,
                text="".join(out_parts),
                offset_seconds=turn.offset_seconds,
            )
        )

    summary = PiiSummary(
        total_redactions=len(all_spans),
        counts=counts,
        spans=tuple(all_spans),
    )
    return RedactedTranscript(turns=tuple(redacted_turns), pii_summary=summary, _redacted_by_service=True)


def redact_customer_ref(
    customer_ref: str | None,
    extra_patterns: Sequence[tuple[str, re.Pattern[str]]] = (),
) -> str | None:
    """Pass optional customer_ref through PII redaction if it matches sensitive patterns."""
    if customer_ref is None:
        return None
    cleaned = customer_ref.strip()
    if not cleaned:
        return None
    detections = detect_pii_in_text(cleaned, extra_patterns=extra_patterns)
    if not detections:
        return cleaned
    out_parts: list[str] = []
    cursor = 0
    for idx, det in enumerate(detections, start=1):
        out_parts.append(cleaned[cursor : det.start])
        out_parts.append(f"[{det.entity_type}_{idx}]")
        cursor = det.end
    out_parts.append(cleaned[cursor:])
    return "".join(out_parts)


def scan_for_unredacted_pii(
    transcript: RedactedTranscript,
    extra_patterns: Sequence[tuple[str, re.Pattern[str]]] = (),
) -> list[str]:
    """Egress guard: verify RedactedTranscript authenticity and re-scan for PII leaks.

    Returns a deduplicated list of entity types detected (never values).
    """
    if not isinstance(transcript, RedactedTranscript) or not transcript._redacted_by_service:
        return ["UNTRUSTED_TRANSCRIPT_OBJECT"]

    found_types: list[str] = []
    seen: set[str] = set()
    for turn in transcript.turns:
        for det in detect_pii_in_text(turn.text, extra_patterns=extra_patterns):
            if det.entity_type not in seen:
                seen.add(det.entity_type)
                found_types.append(det.entity_type)
    return found_types
