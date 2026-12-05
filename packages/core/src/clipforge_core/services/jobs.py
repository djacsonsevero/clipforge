"""Registro de jobs: toda tarefa de negócio tem uma linha em processing_jobs."""

import time
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.enums import ClipStatus, JobStatus, VideoStatus
from clipforge_core.domain.relevance import DEFAULT_QUEUE_PRIORITY
from clipforge_core.models import (
    Clip,
    ProcessingJob,
    ProcessingLog,
    Source,
    SourceVideo,
    YouTubePublication,
)
from clipforge_core.queue import QueueName, celery_app
from clipforge_core.services.errors import NotFoundError

ACTIVE_STATUSES = (JobStatus.QUEUED.value, JobStatus.RUNNING.value, JobStatus.RETRYING.value)
WAITING_STATUSES = (JobStatus.QUEUED.value, JobStatus.RETRYING.value)
FAILABLE_STATUSES = (
    VideoStatus.DOWNLOADING.value,
    VideoStatus.DOWNLOADED.value,
    VideoStatus.TRANSCRIBING.value,
    VideoStatus.ANALYZING.value,
)
# Sem worker por este tempo, a mensagem provavelmente se perdeu.
STALE_WAITING = timedelta(hours=1)
# A fila de mídia atende um job por vez, e uma transcrição pode levar horas.
STALE_WAITING_MEDIA = timedelta(hours=24)
STALE_RUNNING_MARGIN = timedelta(minutes=2)
# Job que informa progresso e para de avançar por este tempo foi encerrado no meio, por exemplo
# por falta de memória: não precisa esperar o limite total, que na transcrição é de horas.
STALE_PROGRESS = timedelta(minutes=20)
STALLED_MESSAGE = (
    "O job parou de avançar; o processo provavelmente foi encerrado (falta de memória?)."
)


def create_job(
    session: Session,
    *,
    job_type: str,
    queue: str,
    idempotency_key: str,
    timeout_seconds: int,
    max_attempts: int,
    entity_type: str | None = None,
    entity_id: str | None = None,
    payload: dict[str, Any] | None = None,
    priority: int = DEFAULT_QUEUE_PRIORITY,
) -> ProcessingJob | None:
    """Devolve None se a chave já foi usada: o mesmo trabalho não entra duas vezes."""
    job_id = session.execute(
        insert(ProcessingJob)
        .values(
            id=uuid.uuid4(),
            job_type=job_type,
            queue=queue,
            status=JobStatus.QUEUED.value,
            idempotency_key=idempotency_key,
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
            entity_type=entity_type,
            entity_id=entity_id,
            payload=payload,
            priority=priority,
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(ProcessingJob.id)
    ).scalar_one_or_none()
    return session.get(ProcessingJob, job_id) if job_id else None


def enqueue(job: ProcessingJob) -> None:
    """Chame depois do commit, senão o worker pode receber um job que ainda não existe."""
    celery_app.send_task(job.job_type, args=[str(job.id)], queue=job.queue, priority=job.priority)


def has_active_job(session: Session, job_type: str, entity_id: str) -> bool:
    found = session.scalar(
        select(ProcessingJob.id)
        .where(
            ProcessingJob.job_type == job_type,
            ProcessingJob.entity_id == entity_id,
            ProcessingJob.status.in_(ACTIVE_STATUSES),
        )
        .limit(1)
    )
    return found is not None


def claim_job(session: Session, job_id: uuid.UUID, task_id: str | None) -> ProcessingJob | None:
    """Só um worker assume o job; uma mensagem reentregue não o executa de novo."""
    claimed = session.execute(
        update(ProcessingJob)
        .where(ProcessingJob.id == job_id, ProcessingJob.status.in_(WAITING_STATUSES))
        .values(
            status=JobStatus.RUNNING.value,
            attempt=ProcessingJob.attempt + 1,
            celery_task_id=task_id,
            started_at=datetime.now(UTC),
            finished_at=None,
            error_type=None,
            error_message=None,
            progress=None,
        )
        .returning(ProcessingJob.id)
    ).scalar_one_or_none()
    if claimed is None:
        return None
    return session.get(ProcessingJob, claimed, populate_existing=True)


def _finish(
    job: ProcessingJob,
    status: JobStatus,
    *,
    now: datetime,
    result: dict[str, Any] | None = None,
    error_type: str | None = None,
    error_message: str | None = None,
) -> None:
    job.status = status.value
    job.finished_at = now
    if job.started_at is not None:
        job.duration_ms = int((now - job.started_at).total_seconds() * 1000)
    job.result = result
    job.error_type = error_type
    job.error_message = error_message


def succeed_job(session: Session, job: ProcessingJob, result: dict[str, Any]) -> None:
    _finish(job, JobStatus.SUCCEEDED, now=datetime.now(UTC), result=result)
    job.progress = 1.0
    log_job(session, job, "INFO", "Concluído.", result)


def skip_job(session: Session, job: ProcessingJob, reason: str, result: dict[str, Any]) -> None:
    _finish(
        job,
        JobStatus.SKIPPED,
        now=datetime.now(UTC),
        result=result,
        error_type=reason,
    )
    log_job(session, job, "INFO", "Ignorado.", {"reason": reason})


def fail_job(session: Session, job: ProcessingJob, error_type: str, message: str) -> None:
    _finish(
        job, JobStatus.FAILED, now=datetime.now(UTC), error_type=error_type, error_message=message
    )
    log_job(session, job, "ERROR", message, {"error_type": error_type})
    # Sem isto, o vídeo ficaria preso em um estado de "em andamento" que nunca termina.
    if job.entity_type == "video" and job.entity_id:
        session.execute(
            update(SourceVideo)
            .where(
                SourceVideo.id == uuid.UUID(job.entity_id),
                SourceVideo.processing_status.in_(FAILABLE_STATUSES),
            )
            .values(processing_status=VideoStatus.FAILED.value)
        )
    if job.entity_type == "clip" and job.entity_id:
        session.execute(
            update(Clip)
            .where(Clip.id == uuid.UUID(job.entity_id), Clip.status == ClipStatus.EDITING.value)
            .values(status=ClipStatus.FAILED.value, rejection_reason=message)
        )
    if job.entity_type == "publication" and job.entity_id:
        # A publicação falha com o motivo e o corte volta a aprovado, para tentar de novo.
        publication_id = uuid.UUID(job.entity_id)
        session.execute(
            update(YouTubePublication)
            .where(YouTubePublication.id == publication_id)
            .values(status="FAILED", error_message=message)
        )
        session.execute(
            update(Clip)
            .where(
                Clip.id
                == select(YouTubePublication.clip_id)
                .where(YouTubePublication.id == publication_id)
                .scalar_subquery(),
                Clip.status == ClipStatus.SCHEDULED.value,
            )
            .values(status=ClipStatus.APPROVED.value)
        )


def mark_retrying(session: Session, job: ProcessingJob, error_type: str, message: str) -> None:
    job.status = JobStatus.RETRYING.value
    job.error_type = error_type
    job.error_message = message
    log_job(session, job, "WARNING", message, {"attempt": job.attempt})


def log_job(
    session: Session,
    job: ProcessingJob,
    level: str,
    message: str,
    context: dict[str, Any] | None = None,
) -> None:
    session.add(ProcessingLog(job_id=job.id, level=level, message=message, context=context))


def reap_stale_jobs(session: Session, *, now: datetime) -> int:
    """Encerra jobs sem chance de terminar, como os de um worker que morreu no meio."""
    candidates = session.scalars(
        select(ProcessingJob).where(ProcessingJob.status.in_(ACTIVE_STATUSES))
    ).all()
    reaped = 0
    for job in candidates:
        message = "O job foi interrompido e não terminou."
        if job.status == JobStatus.RUNNING.value and job.started_at is not None:
            deadline = job.started_at + timedelta(seconds=job.timeout_seconds)
            stale = now > deadline + STALE_RUNNING_MARGIN
            if not stale and job.progress is not None and job.progress < 1:
                stale = now > job.updated_at + STALE_PROGRESS
                message = STALLED_MESSAGE
        else:
            limit = STALE_WAITING_MEDIA if job.queue == QueueName.MEDIA.value else STALE_WAITING
            stale = now > job.updated_at + limit
        if stale:
            fail_job(session, job, "STALE", message)
            reaped += 1
    return reaped


def list_jobs(
    session: Session,
    *,
    status: JobStatus | None = None,
    job_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[ProcessingJob], int]:
    query = select(ProcessingJob).order_by(ProcessingJob.created_at.desc(), ProcessingJob.id)
    if status is not None:
        query = query.where(ProcessingJob.status == status.value)
    if job_type is not None:
        query = query.where(ProcessingJob.job_type == job_type)
    if entity_id is not None:
        query = query.where(ProcessingJob.entity_id == entity_id)
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    return list(session.scalars(query.limit(limit).offset(offset))), total


def get_job(session: Session, job_id: uuid.UUID) -> ProcessingJob:
    job = session.get(ProcessingJob, job_id)
    if job is None:
        raise NotFoundError("Job não encontrado.")
    return job


def list_job_logs(session: Session, job_id: uuid.UUID) -> list[ProcessingLog]:
    return list(
        session.scalars(
            select(ProcessingLog).where(ProcessingLog.job_id == job_id).order_by(ProcessingLog.id)
        )
    )


# Progresso


ProgressCallback = Callable[[float], None]
PROGRESS_MIN_INTERVAL_SECONDS = 5.0
PROGRESS_MIN_STEP = 0.01


class ProgressReporter:
    """Grava a fração concluída de um job em execução, sem sobrecarregar o banco.

    Usa uma sessão própria e curta: a do job pode estar no meio de uma transação, ou fechada
    de propósito durante um trabalho longo. Grava no máximo a cada poucos segundos, e só se o
    avanço for perceptível. Uma falha ao gravar nunca interrompe o trabalho.
    """

    def __init__(
        self,
        job_id: uuid.UUID,
        *,
        min_interval: float = PROGRESS_MIN_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.job_id = job_id
        self.min_interval = min_interval
        self._clock = clock
        self._last_at: float | None = None
        self._last_value = 0.0

    def __call__(self, fraction: float) -> None:
        value = min(max(float(fraction), 0.0), 1.0)
        now = self._clock()
        if self._last_at is not None and (
            now - self._last_at < self.min_interval or value - self._last_value < PROGRESS_MIN_STEP
        ):
            return
        self._last_at = now
        self._last_value = value
        try:
            with get_session_factory()() as session:
                session.execute(
                    update(ProcessingJob)
                    .where(
                        ProcessingJob.id == self.job_id,
                        ProcessingJob.status == JobStatus.RUNNING.value,
                    )
                    .values(progress=value)
                )
                session.commit()
        except Exception:  # noqa: S110
            # Progresso é informativo: perder uma atualização não pode derrubar o job.
            pass


def entity_labels(session: Session, items: Iterable[ProcessingJob]) -> dict[str, str]:
    """Nome legível da entidade de cada job: título do vídeo ou nome da fonte."""
    ids: dict[str, set[uuid.UUID]] = {
        "video": set(),
        "source": set(),
        "clip": set(),
        "publication": set(),
    }
    for job in items:
        if job.entity_type in ids and job.entity_id:
            try:
                ids[job.entity_type].add(uuid.UUID(job.entity_id))
            except ValueError:
                continue
    labels: dict[str, str] = {}
    if ids["video"]:
        for video_id, title, external in session.execute(
            select(SourceVideo.id, SourceVideo.title, SourceVideo.source_video_id).where(
                SourceVideo.id.in_(ids["video"])
            )
        ):
            labels[str(video_id)] = title or external
    if ids["source"]:
        for source_id, name in session.execute(
            select(Source.id, Source.name).where(Source.id.in_(ids["source"]))
        ):
            labels[str(source_id)] = name
    if ids["clip"]:
        for clip_id, title in session.execute(
            select(Clip.id, Clip.title).where(Clip.id.in_(ids["clip"]))
        ):
            labels[str(clip_id)] = title
    if ids["publication"]:
        for publication_id, title in session.execute(
            select(YouTubePublication.id, Clip.title)
            .join(Clip, Clip.id == YouTubePublication.clip_id)
            .where(YouTubePublication.id.in_(ids["publication"]))
        ):
            labels[str(publication_id)] = title
    return labels
