"""Tarefas do Discovery Engine. As regras ficam em clipforge_core.services.discovery."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.orm import Session

from clipforge_core.config import get_settings
from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.catalog import CatalogPermanentError, VideoCatalog
from clipforge_core.domain.enums import JobStatus
from clipforge_core.models import ProcessingJob
from clipforge_core.queue import celery_app
from clipforge_core.services import clip_selection, discovery, jobs, publishing, scheduler_state
from clipforge_core.services.quota import DbQuotaGuard, quota_status
from clipforge_worker.runner import WorkResult, run_job
from clipforge_youtube.client import YouTubeClient

logger = structlog.get_logger(__name__)

DISPATCH_TASK = "discovery.dispatch"
MISSING_KEY_MESSAGE = "Defina YOUTUBE_API_KEY no .env para consultar o YouTube."


def youtube_key() -> str | None:
    key = get_settings().youtube_api_key
    return key.get_secret_value() if key else None


@contextmanager
def open_catalog() -> Iterator[VideoCatalog | None]:
    key = youtube_key()
    if key is None:
        yield None
        return
    client = YouTubeClient(key, DbQuotaGuard())
    try:
        yield client
    finally:
        client.close()


def discover_work(session: Session, job: ProcessingJob) -> WorkResult:
    with open_catalog() as catalog:
        if catalog is None:
            raise CatalogPermanentError(MISSING_KEY_MESSAGE)
        outcome = discovery.discover_source(session, uuid.UUID(str(job.entity_id)), catalog)
    return WorkResult(outcome.as_dict(), skipped_reason=outcome.denied_reason)


def refresh_work(session: Session, _: ProcessingJob) -> WorkResult:
    with open_catalog() as catalog:
        exhausted = quota_status(session, now=datetime.now(UTC)).exhausted
        outcome = discovery.refresh_metadata(session, None if exhausted else catalog)
    return WorkResult(outcome.as_dict())


@celery_app.task(
    bind=True,
    name=discovery.DISCOVER_SOURCE_JOB,
    soft_time_limit=discovery.DISCOVER_TIMEOUT_SECONDS,
    time_limit=discovery.DISCOVER_TIMEOUT_SECONDS + 30,
)
def discover_source(self: Any, job_id: str) -> None:
    run_job(self, job_id, discover_work)


@celery_app.task(
    bind=True,
    name=discovery.REFRESH_METADATA_JOB,
    soft_time_limit=discovery.REFRESH_TIMEOUT_SECONDS,
    time_limit=discovery.REFRESH_TIMEOUT_SECONDS + 30,
)
def refresh_metadata(self: Any, job_id: str) -> None:
    run_job(self, job_id, refresh_work)


@celery_app.task(name=DISPATCH_TASK, soft_time_limit=30, time_limit=40)
def dispatch() -> dict[str, int]:
    """Um ciclo do agendador. O sinal de vida só é gravado se o ciclo inteiro funcionou."""
    configured = youtube_key() is not None
    with get_session_factory()() as session:
        created = discovery.dispatch_due_jobs(session, youtube_key_configured=configured)
        created += clip_selection.dispatch_pending(
            session, llm_configured=get_settings().anthropic_api_key is not None
        )
        created += publishing.dispatch_waiting(session)
        session.commit()
        for job in created:
            try:
                jobs.enqueue(job)
            except Exception:
                logger.exception("job_enqueue_failed", job_id=str(job.id))
                if job.status == JobStatus.QUEUED.value:
                    jobs.fail_job(session, job, "ENQUEUE_FAILED", "Falha ao enviar para a fila.")
                    session.commit()
    scheduler_state.record_tick(youtube_key_configured=configured)
    return {"created": len(created)}
