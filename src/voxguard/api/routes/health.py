"""Liveness and readiness probe endpoints."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from voxguard.api.errors import ApiError
from voxguard.db.session import get_db

router = APIRouter(tags=["health"])


def _expected_alembic_head() -> str | None:
    ini_path = Path("alembic.ini")
    if not ini_path.is_file():
        return None
    cfg = Config(str(ini_path))
    script = ScriptDirectory.from_config(cfg)
    return script.get_current_head()


@router.get("/health/live")
def health_live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
def health_ready(session: Session = Depends(get_db)) -> dict[str, str | None]:
    try:
        session.execute(text("SELECT 1")).scalar_one()
        current_rev = session.execute(
            text("SELECT version_num FROM alembic_version LIMIT 1")
        ).scalar_one_or_none()
    except Exception as exc:
        raise ApiError(
            status_code=503,
            code="NOT_READY",
            message="Database is unavailable or schema is not initialized.",
            headers={"Retry-After": "5"},
        ) from exc

    expected_head = _expected_alembic_head()
    if expected_head and current_rev != expected_head:
        raise ApiError(
            status_code=503,
            code="MIGRATIONS_PENDING",
            message=f"Database schema revision ({current_rev}) does not match head ({expected_head}).",
            headers={"Retry-After": "5"},
        )

    return {"status": "ready", "alembic_revision": current_rev}
