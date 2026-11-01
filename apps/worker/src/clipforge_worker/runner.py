"""Ciclo de vida de um job: assume, executa, registra o resultado e decide se repete."""

import random
import uuid
from collections.abc import Callable
from typing import Any, Protocol

import structlog
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.orm import Session

from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.catalog import CatalogError, CatalogTransientError
from clipforge_core.models import ProcessingJob
from clipforge_core.services import jobs

logger = structlog.get_logger(__name__)

BASE_RETRY_SECONDS = 30
MAX_RETRY_SECONDS = 900

Work = Callable[[Session, ProcessingJob], "WorkResult"]


class WorkResult:
    def __init__(
        self,
        result: dict[str, Any],
        *,
        skipped_reason: str | None = None,
        next_jobs: list[ProcessingJob] | None = None,
    ) -> None:
        self.result = result
        self.skipped_reason = skipped_reason
        self.next_jobs = next_jobs or []


class RetryableTask(Protocol):
    @property
    def request(self) -> Any: ...

    def retry(self, *, countdown: float, max_retries: int | None) -> Any: ...


def retry_delay(attempt: int) -> float:
    """Espera exponencial com variação aleatória, para repetições não saírem todas juntas."""
    delay = min(BASE_RETRY_SECONDS * 2 ** max(attempt - 1, 0), MAX_RETRY_SECONDS)
    return float(delay + random.uniform(0, delay / 4))  # noqa: S311


def run_job(task: RetryableTask, job_id: str, work: Work, *, retry_on_timeout: bool = True) -> None:
    log = logger.bind(job_id=job_id)
    with get_session_factory()() as session:
        job = jobs.claim_job(session, uuid.UUID(job_id), task.request.id)
        session.commit()
        if job is None:
            # Mensagem repetida ou de um job encerrado: outro processo já cuidou dele.
            log.info("job_not_claimed")
            return

        delay: float | None = None
        next_jobs: list[ProcessingJob] = []
        try:
            outcome = work(session, job)
        except (CatalogTransientError, SoftTimeLimitExceeded) as exc:
            session.rollback()
            error_type = type(exc).__name__
            message = (
                exc.message if isinstance(exc, CatalogError) else "O job excedeu o tempo limite."
            )
            log.warning("job_transient_error", error_type=error_type, attempt=job.attempt)
            repeatable = retry_on_timeout or not isinstance(exc, SoftTimeLimitExceeded)
            if repeatable and job.attempt < job.max_attempts:
                jobs.mark_retrying(session, job, error_type, message)
                delay = retry_delay(job.attempt)
            else:
                jobs.fail_job(session, job, error_type, message)
        except CatalogError as exc:
            session.rollback()
            log.warning("job_failed", error_type=type(exc).__name__)
            jobs.fail_job(session, job, type(exc).__name__, exc.message)
        except Exception:
            session.rollback()
            # O detalhe vai só para o log: pode conter URLs ou dados internos.
            log.exception("job_crashed")
            jobs.fail_job(session, job, "INTERNAL_ERROR", "Erro interno; consulte os logs.")
        else:
            if outcome.skipped_reason:
                jobs.skip_job(session, job, outcome.skipped_reason, outcome.result)
            else:
                jobs.succeed_job(session, job, outcome.result)
                next_jobs = outcome.next_jobs
        session.commit()

        # Só depois do commit, senão o worker poderia receber um job que ainda não existe.
        for next_job in next_jobs:
            try:
                jobs.enqueue(next_job)
            except Exception:
                log.exception("job_enqueue_failed", next_job_id=str(next_job.id))
                jobs.fail_job(session, next_job, "ENQUEUE_FAILED", "Falha ao enviar para a fila.")
                session.commit()

    if delay is not None:
        raise task.retry(countdown=delay, max_retries=None)
