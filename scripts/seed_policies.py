"""Idempotently seed default scoring profile and policies from JSON."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from voxguard.db.models import AuditLog, Policy, ScoringProfile
from voxguard.db.session import SessionLocal
from voxguard.schemas.common import RuleType
from voxguard.schemas.policies import validate_rule_definition


def _hash_policy(data: dict[str, Any]) -> str:
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def seed_from_file(path: Path) -> tuple[int, int]:
    """Seed scoring profile and policies from JSON file. Returns (inserted_profiles, inserted_policies)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    profile_data = raw["scoring_profile"]
    policies_data = raw["policies"]

    inserted_profiles = 0
    inserted_policies = 0

    with SessionLocal() as session:
        with session.begin():
            existing_profile = session.execute(
                select(ScoringProfile).where(ScoringProfile.version == int(profile_data["version"]))
            ).scalar_one_or_none()
            if existing_profile is None:
                stmt = (
                    pg_insert(ScoringProfile)
                    .values(
                        version=int(profile_data["version"]),
                        severity_values=profile_data["severity_values"],
                        category_weights=profile_data["category_weights"],
                        thresholds=profile_data["thresholds"],
                        score_floors=profile_data["score_floors"],
                        ai_confidence_threshold=profile_data["ai_confidence_threshold"],
                        is_active=True,
                    )
                    .on_conflict_do_nothing(index_elements=["version"])
                    .returning(ScoringProfile.id)
                )
                if session.execute(stmt).scalar_one_or_none() is not None:
                    inserted_profiles += 1

            for item in policies_data:
                rule_type = RuleType(item["rule_type"])
                normalized_def = validate_rule_definition(rule_type, item["definition"])
                content_hash = _hash_policy(
                    {
                        "policy_key": item["policy_key"],
                        "version": int(item["version"]),
                        "name": item["name"],
                        "category": item["category"],
                        "severity": item["severity"],
                        "rule_type": rule_type.value,
                        "is_critical": bool(item.get("is_critical", False)),
                        "definition": normalized_def,
                    }
                )
                stmt = (
                    pg_insert(Policy)
                    .values(
                        policy_key=item["policy_key"],
                        version=int(item["version"]),
                        name=item["name"],
                        description=item.get("description", ""),
                        category=item["category"],
                        severity=item["severity"],
                        rule_type=rule_type.value,
                        is_critical=bool(item.get("is_critical", False)),
                        definition=normalized_def,
                        enabled=bool(item.get("enabled", True)),
                        content_hash=content_hash,
                        created_by="seed",
                    )
                    .on_conflict_do_nothing(index_elements=["policy_key", "version"])
                    .returning(Policy.id)
                )
                inserted_id = session.execute(stmt).scalar_one_or_none()
                if inserted_id is not None:
                    inserted_policies += 1
                    session.add(
                        AuditLog(
                            event_type="POLICY_CREATED",
                            entity_type="policy",
                            entity_id=inserted_id,
                            actor="seed",
                            details={
                                "policy_key": item["policy_key"],
                                "version": int(item["version"]),
                                "rule_type": rule_type.value,
                                "is_critical": bool(item.get("is_critical", False)),
                            },
                        )
                    )

    return inserted_profiles, inserted_policies


def main() -> int:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "data/policies.default.json")
    if not target.is_file():
        print(f"Seed file not found: {target}", file=sys.stderr)
        return 1
    profiles, policies = seed_from_file(target)
    print(f"Seeded {profiles} scoring profile(s) and {policies} policy version(s) from {target}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
