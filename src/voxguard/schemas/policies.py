"""Schemas for configurable policies and regex safety validation."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from voxguard.schemas.common import PolicyCategory, RuleType, Severity

MAX_REGEX_LENGTH = 500
MAX_PATTERNS_PER_RULE = 50

SUPPORTED_PII_ENTITY_TYPES = frozenset(
    {
        "CARD_NUMBER",
        "CVV",
        "OTP",
        "AADHAAR",
        "PAN",
        "IFSC",
        "PHONE",
        "EMAIL",
        "ACCOUNT_NUMBER",
        "DOB",
        "PASSWORD",
    }
)


def _has_nested_unbounded_quantifier(pattern: str) -> bool:
    """Detect nested unbounded quantifiers and repeated overlapping wildcards (ReDoS guard).

    Parses groups (...) respecting character classes [...] and backslash escapes.
    Flags any group containing an unbounded quantifier (*, +, {m,}) or alternation
    when that group itself is immediately quantified by an unbounded quantifier.
    Also rejects adjacent unbounded dot/whitespace wildcards such as `.*.*`.
    """
    if re.search(r"(?:\.\*|\.\+|\\s\*|\\s\+|\\w\*|\\w\+){2,}", pattern):
        return True

    stack: list[dict[str, bool]] = []
    i = 0
    n = len(pattern)
    in_char_class = False

    def _read_quantifier(pos: int) -> tuple[bool, int]:
        if pos >= n:
            return False, pos
        ch = pattern[pos]
        if ch in ("*", "+"):
            next_pos = pos + 1
            if next_pos < n and pattern[next_pos] in ("?", "+"):
                next_pos += 1
            return True, next_pos
        if ch == "?":
            next_pos = pos + 1
            if next_pos < n and pattern[next_pos] in ("?", "+"):
                next_pos += 1
            return False, next_pos
        if ch == "{":
            close = pattern.find("}", pos + 1)
            if close != -1:
                body = pattern[pos + 1 : close]
                if re.fullmatch(r"\d+(?:,\d*)?", body):
                    is_unbounded = "," in body and (body.endswith(",") or int(body.split(",")[1]) > 20)
                    next_pos = close + 1
                    if next_pos < n and pattern[next_pos] in ("?", "+"):
                        next_pos += 1
                    return is_unbounded, next_pos
        return False, pos

    while i < n:
        ch = pattern[i]
        if ch == "\\":
            i += 2
            continue
        if in_char_class:
            if ch == "]":
                in_char_class = False
                is_unbounded, next_pos = _read_quantifier(i + 1)
                if next_pos > i + 1:
                    if is_unbounded and stack:
                        stack[-1]["has_unbounded"] = True
                    i = next_pos
                    continue
            i += 1
            continue
        if ch == "[":
            in_char_class = True
            i += 1
            continue
        if ch == "(":
            stack.append({"has_unbounded": False, "has_alt": False})
            i += 1
            continue
        if ch == "|" and stack:
            stack[-1]["has_alt"] = True
            i += 1
            continue
        if ch == ")" and stack:
            group_info = stack.pop()
            outer_unbounded, next_pos = _read_quantifier(i + 1)
            if outer_unbounded and (group_info["has_unbounded"] or group_info["has_alt"]):
                return True
            if stack and (outer_unbounded or group_info["has_unbounded"]):
                stack[-1]["has_unbounded"] = True
            i = next_pos
            continue
        is_unbounded, next_pos = _read_quantifier(i + 1)
        if next_pos > i + 1:
            if is_unbounded and stack:
                stack[-1]["has_unbounded"] = True
            i = next_pos
            continue
        i += 1

    return False


def validate_safe_regex(pattern: str) -> str:
    """Validate regex syntax, length limit, and ReDoS safety."""
    if not pattern or not pattern.strip():
        raise ValueError("Regex pattern must not be empty")
    if len(pattern) > MAX_REGEX_LENGTH:
        raise ValueError(f"Regex pattern exceeds max length ({MAX_REGEX_LENGTH} chars)")
    if _has_nested_unbounded_quantifier(pattern):
        raise ValueError("Regex rejected by static ReDoS screen (nested unbounded quantifier)")
    try:
        re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"Invalid regular expression: {exc}") from exc
    return pattern


SpeakerSelector = Literal["agent", "customer", "system", "any"]


class PatternForbiddenDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker: SpeakerSelector = "agent"
    patterns: list[str] = Field(min_length=1, max_length=MAX_PATTERNS_PER_RULE)
    case_insensitive: bool = True

    @field_validator("patterns")
    @classmethod
    def _check_patterns(cls, patterns: list[str]) -> list[str]:
        return [validate_safe_regex(p) for p in patterns]


class DisclosureRequiredDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker: SpeakerSelector = "agent"
    required_patterns: list[str] = Field(min_length=1, max_length=MAX_PATTERNS_PER_RULE)
    within_first_agent_turns: int | None = Field(default=None, ge=1, le=2000)
    trigger_patterns: list[str] | None = Field(default=None, min_length=1, max_length=MAX_PATTERNS_PER_RULE)
    required_after_trigger_within_agent_turns: int | None = Field(default=None, ge=1, le=2000)
    case_insensitive: bool = True

    @field_validator("required_patterns")
    @classmethod
    def _check_required(cls, patterns: list[str]) -> list[str]:
        return [validate_safe_regex(p) for p in patterns]

    @field_validator("trigger_patterns")
    @classmethod
    def _check_triggers(cls, patterns: list[str] | None) -> list[str] | None:
        if patterns is None:
            return None
        return [validate_safe_regex(p) for p in patterns]

    @model_validator(mode="after")
    def _check_window_mode(self) -> DisclosureRequiredDef:
        has_first = self.within_first_agent_turns is not None
        has_trigger = (
            self.trigger_patterns is not None
            and self.required_after_trigger_within_agent_turns is not None
        )
        if not has_first and not has_trigger:
            raise ValueError(
                "DISCLOSURE_REQUIRED requires either 'within_first_agent_turns' or both "
                "'trigger_patterns' and 'required_after_trigger_within_agent_turns'"
            )
        if (self.trigger_patterns is None) != (self.required_after_trigger_within_agent_turns is None):
            raise ValueError(
                "'trigger_patterns' and 'required_after_trigger_within_agent_turns' must be provided together"
            )
        return self


class EscalationRequiredDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trigger_speaker: SpeakerSelector = "customer"
    trigger_patterns: list[str] = Field(min_length=1, max_length=MAX_PATTERNS_PER_RULE)
    response_speaker: SpeakerSelector = "agent"
    response_patterns: list[str] = Field(min_length=1, max_length=MAX_PATTERNS_PER_RULE)
    within_agent_turns: int = Field(ge=1, le=100)
    case_insensitive: bool = True

    @field_validator("trigger_patterns", "response_patterns")
    @classmethod
    def _check_patterns(cls, patterns: list[str]) -> list[str]:
        return [validate_safe_regex(p) for p in patterns]


class PiiDisclosureDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker: SpeakerSelector = "agent"
    entity_types: list[str] = Field(min_length=1, max_length=32)

    @field_validator("entity_types")
    @classmethod
    def _check_entity_types(cls, entity_types: list[str]) -> list[str]:
        normalized: list[str] = []
        for item in entity_types:
            upper = item.strip().upper()
            if upper not in SUPPORTED_PII_ENTITY_TYPES:
                raise ValueError(f"Unsupported PII entity type '{item}'")
            normalized.append(upper)
        return normalized


class AiContextualDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instruction: str = Field(min_length=10, max_length=2000)
    max_severity: Severity
    requires_evidence_quote: bool = True


def validate_rule_definition(rule_type: RuleType, definition: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a policy definition against its rule_type schema."""
    model_map: dict[RuleType, type[BaseModel]] = {
        RuleType.PATTERN_FORBIDDEN: PatternForbiddenDef,
        RuleType.DISCLOSURE_REQUIRED: DisclosureRequiredDef,
        RuleType.ESCALATION_REQUIRED: EscalationRequiredDef,
        RuleType.PII_DISCLOSURE: PiiDisclosureDef,
        RuleType.AI_CONTEXTUAL: AiContextualDef,
    }
    parsed = model_map[rule_type].model_validate(definition)
    return parsed.model_dump(mode="json")


class PolicyCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_key: str = Field(min_length=3, max_length=64, pattern=r"^[A-Z0-9][A-Z0-9_-]{2,63}$")
    name: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=1000)
    category: PolicyCategory
    severity: Severity
    rule_type: RuleType
    is_critical: bool = False
    enabled: bool = True
    definition: dict[str, Any]

    @model_validator(mode="after")
    def _validate_policy_rules(self) -> PolicyCreateRequest:
        if self.is_critical and self.rule_type == RuleType.AI_CONTEXTUAL:
            raise ValueError("AI_CONTEXTUAL policy cannot have is_critical=true")
        if self.is_critical and self.severity != Severity.CRITICAL:
            raise ValueError("is_critical=true requires severity='CRITICAL'")
        self.definition = validate_rule_definition(self.rule_type, self.definition)
        return self


class PolicyVersionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=1000)
    category: PolicyCategory
    severity: Severity
    rule_type: RuleType
    is_critical: bool = False
    enabled: bool = True
    definition: dict[str, Any]

    @model_validator(mode="after")
    def _validate_policy_rules(self) -> PolicyVersionCreateRequest:
        if self.is_critical and self.rule_type == RuleType.AI_CONTEXTUAL:
            raise ValueError("AI_CONTEXTUAL policy cannot have is_critical=true")
        if self.is_critical and self.severity != Severity.CRITICAL:
            raise ValueError("is_critical=true requires severity='CRITICAL'")
        self.definition = validate_rule_definition(self.rule_type, self.definition)
        return self


class PolicyToggleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class PolicyOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    policy_key: str
    version: int
    name: str
    description: str
    category: PolicyCategory
    severity: Severity
    rule_type: RuleType
    is_critical: bool
    definition: dict[str, Any]
    enabled: bool
    content_hash: str
    created_by: str
    created_at: datetime


class PolicyValidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_type: RuleType
    severity: Severity = Severity.MEDIUM
    category: PolicyCategory = PolicyCategory.CONTEXT_DEPENDENT
    definition: dict[str, Any]
    sample_turns: list[dict[str, Any]] | None = None


class PolicyValidateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid: bool
    normalized_definition: dict[str, Any]
    dry_run_matches: list[dict[str, Any]] = Field(default_factory=list)
