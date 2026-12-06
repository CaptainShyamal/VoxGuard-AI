"""Alembic upgrade -> downgrade -> upgrade migration test (D-03)."""

from __future__ import annotations

import os
import subprocess

import pytest
from sqlalchemy import text

from voxguard.db.session import SessionLocal


@pytest.mark.slow
def test_d03_alembic_upgrade_downgrade_upgrade() -> None:
    env = os.environ.copy()
    subprocess.run(["alembic", "downgrade", "base"], check=True, env=env)
    subprocess.run(["alembic", "upgrade", "head"], check=True, env=env)

    with SessionLocal() as session:
        tables = {
            r[0]
            for r in session.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
                )
            ).all()
        }
    expected_tables = {
        "calls",
        "scoring_profiles",
        "call_analyses",
        "policies",
        "violations",
        "incidents",
        "incident_events",
        "audit_logs",
        "processing_jobs",
        "alembic_version",
    }
    assert expected_tables.issubset(tables)
