"""Structured RFC-7807-style error handling that never leaks secrets or stack traces."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

logger = logging.getLogger("voxguard.api")


class ApiError(Exception):
    """Domain/HTTP error mapped to standard error JSON response."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        details: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or []
        self.headers = headers or {}


def _error_payload(
    *,
    code: str,
    message: str,
    details: list[dict[str, Any]],
    request: Request,
) -> dict[str, Any]:
    req_id = str(getattr(request.state, "request_id", ""))
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": req_id,
        }
    }


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: ApiError) -> JSONResponse:
        headers = {"X-Request-ID": str(getattr(request.state, "request_id", ""))}
        headers.update(exc.headers)
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(
                code=exc.code,
                message=exc.message,
                details=exc.details,
                request=request,
            ),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {
                "field": ".".join(str(p) for p in err.get("loc", [])),
                "reason": str(err.get("msg", "Invalid value")),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=_error_payload(
                code="VALIDATION_ERROR",
                message="Request validation failed.",
                details=details,
                request=request,
            ),
            headers={"X-Request-ID": str(getattr(request.state, "request_id", ""))},
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(
                code=f"HTTP_{exc.status_code}",
                message=str(exc.detail),
                details=[],
                request=request,
            ),
            headers={"X-Request-ID": str(getattr(request.state, "request_id", ""))},
        )

    @app.exception_handler(OperationalError)
    async def handle_db_operational_error(request: Request, exc: OperationalError) -> JSONResponse:
        logger.error("Database operational error (%s)", type(exc).__name__)
        return JSONResponse(
            status_code=503,
            content=_error_payload(
                code="DATABASE_UNAVAILABLE",
                message="Database is temporarily unavailable. Retry shortly.",
                details=[],
                request=request,
            ),
            headers={
                "Retry-After": "5",
                "X-Request-ID": str(getattr(request.state, "request_id", "")),
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled internal error (%s)", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content=_error_payload(
                code="INTERNAL_ERROR",
                message="An unexpected internal error occurred.",
                details=[],
                request=request,
            ),
            headers={"X-Request-ID": str(getattr(request.state, "request_id", ""))},
        )
