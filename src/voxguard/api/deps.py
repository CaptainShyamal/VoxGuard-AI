"""FastAPI dependencies and constant-time API-key authentication."""

from __future__ import annotations

import hmac

from fastapi import Depends, Header, Request

from voxguard.api.errors import ApiError
from voxguard.config import Settings, get_settings


def get_request_id(request: Request) -> str:
    return str(getattr(request.state, "request_id", ""))


def require_ingest_key(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> str:
    """Enforce INGEST_API_KEY via constant-time comparison."""
    expected = settings.INGEST_API_KEY.get_secret_value()
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise ApiError(
            status_code=401,
            code="UNAUTHORIZED",
            message="Missing or invalid ingest API key.",
        )
    return "api:ingest"


def require_dashboard_key(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> str:
    """Enforce DASHBOARD_API_KEY via constant-time comparison."""
    expected = settings.DASHBOARD_API_KEY.get_secret_value()
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise ApiError(
            status_code=401,
            code="UNAUTHORIZED",
            message="Missing or invalid dashboard API key.",
        )
    return "api:dashboard"
