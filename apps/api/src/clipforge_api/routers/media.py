import hashlib
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, HttpUrl
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from clipforge_api.dependencies import AdminWriter, Authenticated, DbSession, client_ip
from clipforge_core.config import get_settings
from clipforge_core.domain.acquisition import extension_of
from clipforge_core.models import ProcessingJob
from clipforge_core.services import jobs, media
from clipforge_core.services.media import BYTES_PER_GB, StoredFile
from clipforge_storage import LocalStorage

router = APIRouter()

FILENAME_MAX_LENGTH = 255


class JobRef(BaseModel):
    job_id: uuid.UUID | None


class AssetUrlIn(BaseModel):
    url: HttpUrl


class AssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    acquisition_method: str
    acquired_from: str | None
    sha256: str
    size_bytes: int
    codec: str | None
    width: int | None
    height: int | None
    duration_seconds: int | None
    created_at: datetime


class SegmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    seq: int
    start_ms: int
    end_ms: int
    text: str
    confidence: float | None
    words: list[dict[str, Any]]


class TranscriptOut(BaseModel):
    id: uuid.UUID
    engine: str
    model: str
    language: str
    avg_confidence: float | None
    processing_seconds: int | None
    created_at: datetime
    segments: list[SegmentOut]
    total_segments: int


class StorageOut(BaseModel):
    total_bytes: int
    free_bytes: int
    min_free_bytes: int
    original_bytes: int
    audio_bytes: int
    original_count: int


def _storage() -> LocalStorage:
    return LocalStorage(get_settings().media_root)


def _enqueue(db: Any, job: ProcessingJob) -> None:
    try:
        jobs.enqueue(job)
    except Exception as exc:
        jobs.fail_job(db, job, "ENQUEUE_FAILED", "Falha ao enviar para a fila.")
        db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "A fila está indisponível. Tente de novo."
        ) from exc


def _check_declared_size(request: Request, limit: int, storage: LocalStorage) -> None:
    declared = request.headers.get("content-length", "")
    size = int(declared) if declared.isdigit() else 0
    if size > limit:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "O arquivo excede o tamanho máximo.")
    if not media.has_enough_space(storage.disk_space().free_bytes, size):
        raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "Pouco espaço livre em disco.")


async def _receive_body(request: Request, path: Any, limit: int) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("wb") as handle:
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(
                    status.HTTP_413_CONTENT_TOO_LARGE, "O arquivo excede o tamanho máximo."
                )
            digest.update(chunk)
            await run_in_threadpool(handle.write, chunk)
    if size == 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "O arquivo está vazio.")
    return digest.hexdigest(), size


@router.put("/videos/{video_id}/asset", status_code=status.HTTP_202_ACCEPTED)
async def upload_asset(
    video_id: uuid.UUID,
    filename: Annotated[str, Query(min_length=1, max_length=FILENAME_MAX_LENGTH)],
    context: AdminWriter,
    request: Request,
    db: DbSession,
) -> JobRef:
    """O corpo é o próprio arquivo: vai direto para o disco, sem passar pela memória."""
    extension = extension_of(filename)
    if extension is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Formato de arquivo não aceito.")
    await run_in_threadpool(media.ensure_can_receive_asset, db, video_id)
    # Encerra a transação: o envio pode levar horas.
    await run_in_threadpool(db.rollback)

    storage = _storage()
    limit = get_settings().upload_max_gb * BYTES_PER_GB
    _check_declared_size(request, limit, storage)
    key = media.original_key(video_id, extension)
    path = storage.path_for(key)
    saved = False
    try:
        sha256, size = await _receive_body(request, path, limit)

        def register() -> ProcessingJob:
            job = media.register_upload(
                db,
                video_id,
                StoredFile(storage_key=key, sha256=sha256, size_bytes=size),
                filename=filename,
                actor_id=context.user.id,
                ip=client_ip(request),
            )
            db.commit()
            return job

        job = await run_in_threadpool(register)
        saved = True
    except ClientDisconnect as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "O envio foi interrompido.") from exc
    finally:
        if not saved:
            storage.delete(key)
    await run_in_threadpool(_enqueue, db, job)
    return JobRef(job_id=job.id)


@router.post("/videos/{video_id}/asset-url", status_code=status.HTTP_202_ACCEPTED)
def request_asset_url(
    video_id: uuid.UUID,
    payload: AssetUrlIn,
    context: AdminWriter,
    request: Request,
    db: DbSession,
) -> JobRef:
    job = media.request_direct_url(
        db, video_id, str(payload.url), actor_id=context.user.id, ip=client_ip(request)
    )
    db.commit()
    _enqueue(db, job)
    return JobRef(job_id=job.id)


@router.post("/videos/{video_id}/retry", status_code=status.HTTP_202_ACCEPTED)
def retry_video(
    video_id: uuid.UUID, context: AdminWriter, request: Request, db: DbSession
) -> JobRef:
    job = media.request_retry(db, video_id, actor_id=context.user.id, ip=client_ip(request))
    db.commit()
    if job is None:
        return JobRef(job_id=None)
    _enqueue(db, job)
    return JobRef(job_id=job.id)


@router.get("/videos/{video_id}/assets")
def list_assets(video_id: uuid.UUID, _: Authenticated, db: DbSession) -> list[AssetOut]:
    return [AssetOut.model_validate(item) for item in media.list_assets(db, video_id)]


@router.get("/videos/{video_id}/transcript")
def get_transcript(
    video_id: uuid.UUID,
    _: Authenticated,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TranscriptOut:
    transcript = media.get_active_transcript(db, video_id)
    if transcript is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Este vídeo ainda não tem transcrição.")
    segments, total = media.list_segments(db, transcript.id, limit=limit, offset=offset)
    return TranscriptOut(
        id=transcript.id,
        engine=transcript.engine,
        model=transcript.model,
        language=transcript.language,
        avg_confidence=transcript.avg_confidence,
        processing_seconds=transcript.processing_seconds,
        created_at=transcript.created_at,
        segments=[SegmentOut.model_validate(item) for item in segments],
        total_segments=total,
    )


@router.get("/storage")
def storage_status(_: Authenticated, db: DbSession) -> StorageOut:
    space = _storage().disk_space()
    summary = media.storage_summary(db)
    return StorageOut(
        total_bytes=space.total_bytes,
        free_bytes=space.free_bytes,
        min_free_bytes=get_settings().storage_min_free_gb * BYTES_PER_GB,
        original_bytes=summary.original_bytes,
        audio_bytes=summary.audio_bytes,
        original_count=summary.original_count,
    )
