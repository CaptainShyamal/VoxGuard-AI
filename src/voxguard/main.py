"""FastAPI application entrypoint for VoxGuard AI."""

from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import RequestResponseEndpoint

from voxguard.api.errors import ApiError, register_exception_handlers
from voxguard.api.routes import analytics, calls, health, incidents, policies, system, violations
from voxguard.config import Settings, get_settings


def create_app(settings_override: Settings | None = None) -> FastAPI:
    settings = settings_override or get_settings()
    logging.basicConfig(level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))

    app = FastAPI(
        title="VoxGuard AI",
        version="0.1.0",
        description="AI Voice Agent Safety & Invariant Verification API",
    )
    if settings_override is not None:
        app.dependency_overrides[get_settings] = lambda: settings_override

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context_and_size_limit(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = req_id

        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > settings.MAX_REQUEST_BYTES:
                    raise ApiError(
                        status_code=413,
                        code="PAYLOAD_TOO_LARGE",
                        message=f"Request size exceeds {settings.MAX_REQUEST_BYTES} bytes limit.",
                    )
            except ValueError:
                pass

        body = await request.body()
        if len(body) > settings.MAX_REQUEST_BYTES:
            raise ApiError(
                status_code=413,
                code="PAYLOAD_TOO_LARGE",
                message=f"Request size exceeds {settings.MAX_REQUEST_BYTES} bytes limit.",
            )

        response = await call_next(request)
        response.headers["X-Request-ID"] = req_id
        return response

    register_exception_handlers(app)

    # Mount health probes at root and under /api/v1
    app.include_router(health.router)
    app.include_router(health.router, prefix="/api/v1")

    for router in (
        calls.router,
        policies.router,
        violations.router,
        incidents.router,
        analytics.router,
        system.router,
    ):
        app.include_router(router, prefix="/api/v1")

    return app


app = create_app()
