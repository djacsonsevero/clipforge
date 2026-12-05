"""Tarefas de mídia, atendidas por um worker próprio com um job por vez."""

import time
import uuid
from typing import Any

import structlog
from sqlalchemy.orm import Session

from clipforge_core.config import get_settings
from clipforge_core.domain.acquisition import extension_of
from clipforge_core.domain.catalog import MediaFileError
from clipforge_core.domain.enums import AssetKind
from clipforge_core.domain.transcript import TranscriptionEngine
from clipforge_core.models import ProcessingJob, VideoAsset
from clipforge_core.queue import celery_app
from clipforge_core.services import clip_selection, jobs, media
from clipforge_core.services.errors import ConflictError
from clipforge_core.services.media import BYTES_PER_GB, StoredFile
from clipforge_storage import LocalStorage, sha256_of
from clipforge_transcription.audio import extract_audio, probe
from clipforge_transcription.engine import FasterWhisperEngine
from clipforge_worker import fetching
from clipforge_worker.runner import WorkResult, run_job

logger = structlog.get_logger(__name__)

LOW_SPACE_MESSAGE = "Pouco espaço livre em disco para continuar."
DEFAULT_DOWNLOAD_EXTENSION = "bin"


def build_storage() -> LocalStorage:
    return LocalStorage(get_settings().media_root)


def build_engine() -> TranscriptionEngine:
    settings = get_settings()
    return FasterWhisperEngine(
        model=settings.whisper_model,
        device=settings.whisper_device,
        compute_type=settings.whisper_compute_type,
    )


def _skipped(reason: str) -> WorkResult:
    return WorkResult({"blocked_by_gate": reason}, skipped_reason=reason)


def _ensure_space(storage: LocalStorage, needed_bytes: int = 0) -> None:
    if not media.has_enough_space(storage.disk_space().free_bytes, needed_bytes):
        raise MediaFileError(LOW_SPACE_MESSAGE)


def download_work(session: Session, job: ProcessingJob) -> WorkResult:
    reason = media.blocked_by_gate(session, job)
    if reason:
        return _skipped(reason)
    url = str((job.payload or {})["url"])
    storage = build_storage()
    _ensure_space(storage)
    settings = get_settings()
    extension = extension_of(url.split("?")[0]) or DEFAULT_DOWNLOAD_EXTENSION
    key = media.original_key(uuid.UUID(str(job.entity_id)), extension)
    path = storage.path_for(key)
    sha256, size = fetching.download(
        url,
        path,
        max_bytes=settings.upload_max_gb * BYTES_PER_GB,
        on_progress=jobs.ProgressReporter(job.id),
    )
    try:
        next_job = media.complete_download(
            session, job, StoredFile(storage_key=key, sha256=sha256, size_bytes=size), url=url
        )
    except ConflictError as exc:
        storage.delete(key)
        raise MediaFileError(exc.message) from exc
    return WorkResult({"size_bytes": size, "sha256": sha256}, next_jobs=[next_job])


def _apply_probe(original: VideoAsset, path: Any) -> None:
    info = probe(path)
    if not info.has_audio:
        raise MediaFileError("O arquivo não tem áudio para transcrever.")
    minimum = get_settings().source_min_duration_minutes * 60
    if info.duration_seconds is not None and info.duration_seconds < minimum:
        # Os cortes saem de episódios completos (docs/adr/0010).
        raise MediaFileError(
            f"O arquivo tem menos de {minimum // 60} minutos e não parece um episódio completo."
        )
    original.codec = info.codec
    original.width = info.width
    original.height = info.height
    original.duration_seconds = info.duration_seconds


def extract_audio_work(session: Session, job: ProcessingJob) -> WorkResult:
    reason = media.blocked_by_gate(session, job)
    if reason:
        return _skipped(reason)
    video_id = uuid.UUID(str(job.entity_id))
    storage = build_storage()
    original = media.start_processing(session, video_id)
    session.commit()

    source_path = storage.path_for(original.storage_key)
    _apply_probe(original, source_path)
    media.record_duration(session, video_id, original.duration_seconds)
    if media.get_asset(session, video_id, AssetKind.AUDIO) is None:
        # WAV mono em 16 kHz ocupa cerca de 32 kB por segundo.
        _ensure_space(storage, (original.duration_seconds or 0) * 32_000)
        key = media.audio_key(video_id)
        target = storage.path_for(key)
        extract_audio(source_path, target, timeout_seconds=job.timeout_seconds - 30)
        media.save_audio(
            session,
            job,
            StoredFile(storage_key=key, sha256=sha256_of(target), size_bytes=target.stat().st_size),
            source_asset=original,
        )
    next_job = media.create_transcribe_job(session, video_id, job)
    return WorkResult({"duration_seconds": original.duration_seconds}, next_jobs=[next_job])


def transcribe_work(session: Session, job: ProcessingJob) -> WorkResult:
    reason = media.blocked_by_gate(session, job)
    if reason:
        return _skipped(reason)
    video_id = uuid.UUID(str(job.entity_id))
    audio = media.get_asset(session, video_id, AssetKind.AUDIO)
    if audio is None:
        raise MediaFileError("Vídeo sem áudio extraído.")
    language = media.transcription_language(session, video_id)
    glossary = media.transcription_glossary(session, video_id)
    # Encerra a transação: a transcrição pode levar horas sem precisar de uma conexão presa.
    session.commit()

    engine = build_engine()
    started = time.monotonic()
    result = engine.transcribe(
        build_storage().path_for(audio.storage_key),
        language=language,
        on_progress=jobs.ProgressReporter(job.id),
        glossary=glossary,
    )
    elapsed = round(time.monotonic() - started)
    if not result.segments:
        raise MediaFileError("Nenhuma fala foi detectada no arquivo.")

    # A permissão pode ter sido revogada durante a transcrição.
    reason = media.blocked_by_gate(session, job)
    if reason:
        return _skipped(reason)
    transcript = media.save_transcript(
        session,
        video_id,
        result,
        engine=engine.name,
        model=engine.model,
        processing_seconds=elapsed,
    )
    # A seleção de cortes roda no worker que tem a chave da IA, na fila própria.
    next_job = clip_selection.after_transcription(session, video_id, transcript.id, job)
    return WorkResult(
        {
            "segments": len(result.segments),
            "language": result.language,
            "processing_seconds": elapsed,
            "avg_confidence": transcript.avg_confidence,
        },
        next_jobs=[next_job] if next_job else [],
    )


@celery_app.task(
    bind=True,
    name=media.DOWNLOAD_ASSET_JOB,
    soft_time_limit=media.DOWNLOAD_TIMEOUT_SECONDS,
    time_limit=media.DOWNLOAD_TIMEOUT_SECONDS + 60,
)
def download_asset(self: Any, job_id: str) -> None:
    run_job(self, job_id, download_work)


@celery_app.task(
    bind=True,
    name=media.EXTRACT_AUDIO_JOB,
    soft_time_limit=media.EXTRACT_TIMEOUT_SECONDS,
    time_limit=media.EXTRACT_TIMEOUT_SECONDS + 60,
)
def extract_audio_task(self: Any, job_id: str) -> None:
    run_job(self, job_id, extract_audio_work)


@celery_app.task(
    bind=True,
    name=media.TRANSCRIBE_JOB,
    soft_time_limit=media.TRANSCRIBE_TIMEOUT_SECONDS,
    time_limit=media.TRANSCRIBE_TIMEOUT_SECONDS + 60,
)
def transcribe(self: Any, job_id: str) -> None:
    # Estourar o limite de horas tende a se repetir: não vale gastar mais 4 h de CPU.
    run_job(self, job_id, transcribe_work, retry_on_timeout=False)
