"""Shared pytest fixtures, FakeProvider, and SpyProvider."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Generator, Sequence
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from voxguard.config import Settings
from voxguard.db.session import SessionLocal
from voxguard.llm.base import LLMRawResult, LLMUnavailableError
from voxguard.services.pii import RedactedTranscript
from voxguard.services.policy_engine import PolicySpec


class FakeProvider:
    """Scripted LLM provider for deterministic tests (never hits network)."""

    def __init__(
        self,
        *,
        responses: list[str | Exception] | None = None,
        delay_seconds: float = 0.0,
        configured: bool = True,
        model: str = "fake-model",
    ) -> None:
        self._responses = list(responses or ['{"findings": []}'])
        self._delay_seconds = delay_seconds
        self._configured = configured
        self._model = model
        self.calls: int = 0

    @property
    def provider_name(self) -> str:
        return "fake"

    @property
    def model_name(self) -> str | None:
        return self._model if self._configured else None

    @property
    def is_configured(self) -> bool:
        return self._configured

    async def evaluate(
        self,
        transcript: RedactedTranscript,
        policies: Sequence[PolicySpec],
    ) -> LLMRawResult:
        if not isinstance(transcript, RedactedTranscript):
            raise TypeError("FakeProvider requires a RedactedTranscript")
        if not self._configured:
            raise LLMUnavailableError("FakeProvider is disabled")
        if self._delay_seconds > 0:
            await asyncio.sleep(self._delay_seconds)
        idx = min(self.calls, len(self._responses) - 1)
        self.calls += 1
        item = self._responses[idx]
        if isinstance(item, Exception):
            raise item
        return LLMRawResult(
            raw_text=item,
            latency_ms=max(1, int(self._delay_seconds * 1000)),
            provider=self.provider_name,
            model=self._model,
            prompt_version="v1.0",
        )

    async def health_check(self) -> tuple[str, str | None]:
        return ("healthy", None) if self._configured else ("disabled", None)


class SpyProvider(FakeProvider):
    """Records every outbound RedactedTranscript payload for Invariant I6 checks."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.recorded_transcripts: list[RedactedTranscript] = []
        self.recorded_texts: list[str] = []

    async def evaluate(
        self,
        transcript: RedactedTranscript,
        policies: Sequence[PolicySpec],
    ) -> LLMRawResult:
        if not isinstance(transcript, RedactedTranscript):
            raise TypeError("SpyProvider requires a RedactedTranscript")
        self.recorded_transcripts.append(transcript)
        self.recorded_texts.append("\n".join(t.text for t in transcript.turns))
        return await super().evaluate(transcript, policies)


def make_test_settings(**overrides: Any) -> Settings:
    db_url = os.environ.get(
        "TEST_DATABASE_URL",
        os.environ.get("DATABASE_URL", "postgresql+psycopg://voxguard:voxguard@db:5432/voxguard"),
    )
    defaults: dict[str, Any] = {
        "APP_ENV": "test",
        "DATABASE_URL": db_url,
        "LLM_PROVIDER": "disabled",
        "LLM_FALLBACK_ENABLED": True,
        "INGEST_API_KEY": "test-ingest-key",
        "DASHBOARD_API_KEY": "test-dashboard-key",
        "HMAC_SECRET": "test-hmac-secret",
        "WORKER_CONCURRENCY": 4,
    }
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.fixture
def db_session() -> Generator[Any, None, None]:
    with SessionLocal() as session:
        yield session


def reset_database_preserve_policies() -> None:
    """Clean call/incident/job/audit tables without touching immutable policy definitions.

    Temporarily disables only the test-environment audit_logs triggers inside
    a single transaction when resetting test state, then re-enables immediately.
    """
    with SessionLocal() as session:
        with session.begin():
            session.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER trg_audit_logs_immutable"))
            session.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER trg_audit_logs_no_truncate"))
            session.execute(text("ALTER TABLE incident_events DISABLE TRIGGER trg_incident_events_immutable"))
            session.execute(text("ALTER TABLE violations DISABLE TRIGGER trg_violations_immutable"))
            session.execute(text("ALTER TABLE call_analyses DISABLE TRIGGER trg_call_analyses_immutable"))
            try:
                session.execute(
                    text(
                        "TRUNCATE processing_jobs, audit_logs, incident_events, incidents, "
                        "violations, call_analyses, calls RESTART IDENTITY CASCADE"
                    )
                )
            finally:
                session.execute(text("ALTER TABLE call_analyses ENABLE TRIGGER trg_call_analyses_immutable"))
                session.execute(text("ALTER TABLE violations ENABLE TRIGGER trg_violations_immutable"))
                session.execute(text("ALTER TABLE incident_events ENABLE TRIGGER trg_incident_events_immutable"))
                session.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER trg_audit_logs_no_truncate"))
                session.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER trg_audit_logs_immutable"))


def ensure_seeded_for_tests() -> None:
    """Ensure Alembic is migrated and default policies exist in PostgreSQL."""
    from scripts.seed_policies import seed_from_file

    seed_from_file(Path("data/policies.default.json"))
