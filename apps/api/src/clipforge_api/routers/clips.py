"""Cortes editados: geração, consulta e o arquivo final (docs/adr/0011)."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from clipforge_api.dependencies import AdminWriter, Authenticated, DbSession, Writer, client_ip
from clipforge_core.config import get_settings
from clipforge_core.domain.editing import youtube_chapters
from clipforge_core.domain.enums import ClipStatus
from clipforge_core.models import Clip, ProcessingJob, SourceVideo, YouTubePublication
from clipforge_core.services import editing, jobs, publishing
from clipforge_storage import LocalStorage

router = APIRouter()


class RenderJobOut(BaseModel):
    clip_id: uuid.UUID
    job_id: uuid.UUID


class ClipJobOut(BaseModel):
    id: uuid.UUID
    status: str
    progress: float | None
    started_at: datetime | None
    created_at: datetime
    error_message: str | None


class PublicationOut(BaseModel):
    status: str
    youtube_video_id: str | None
    url: str | None
    privacy_status: str | None
    publish_at: datetime | None
    uploaded_at: datetime | None
    error_message: str | None


def publication_out(publication: YouTubePublication | None) -> PublicationOut | None:
    if publication is None:
        return None
    video_id = publication.youtube_video_id
    return PublicationOut(
        status=publication.status,
        youtube_video_id=video_id,
        url=f"https://www.youtube.com/watch?v={video_id}" if video_id else None,
        privacy_status=publication.privacy_status,
        publish_at=publication.publish_at,
        uploaded_at=publication.uploaded_at,
        error_message=publication.error_message,
    )


class ClipOut(BaseModel):
    id: uuid.UUID
    candidate_id: uuid.UUID
    source_video_id: uuid.UUID
    video_title: str | None
    status: ClipStatus
    title: str
    start_ms: int
    end_ms: int
    version: int
    duration_ms: int | None
    size_bytes: int | None
    width: int | None
    height: int | None
    chapters: list[dict[str, Any]]
    chapters_text: str
    qc_report: dict[str, Any] | None
    render_settings: dict[str, Any] | None
    rejection_reason: str | None
    has_file: bool
    has_captions: bool
    has_thumbnail: bool
    thumbnail_text: str | None
    title_options: list[str]
    description: str | None
    authenticity: dict[str, Any] | None
    contains_synthetic_media: bool
    reviewed_at: datetime | None
    publication: PublicationOut | None = None
    last_job: ClipJobOut | None
    created_at: datetime
    updated_at: datetime


def _last_jobs(db: Any, clip_ids: list[uuid.UUID]) -> dict[str, ProcessingJob]:
    if not clip_ids:
        return {}
    rows = db.scalars(
        select(ProcessingJob)
        .where(
            ProcessingJob.job_type == editing.RENDER_CLIP_JOB,
            ProcessingJob.entity_id.in_([str(item) for item in clip_ids]),
        )
        .order_by(ProcessingJob.created_at)
    )
    return {job.entity_id: job for job in rows if job.entity_id}


def _to_out(
    clip: Clip,
    video_title: str | None,
    job: ProcessingJob | None,
    publication: YouTubePublication | None = None,
) -> ClipOut:
    return ClipOut(
        id=clip.id,
        candidate_id=clip.candidate_id,
        source_video_id=clip.source_video_id,
        video_title=video_title,
        status=ClipStatus(clip.status),
        title=clip.title,
        start_ms=clip.start_ms,
        end_ms=clip.end_ms,
        version=clip.version,
        duration_ms=clip.duration_ms,
        size_bytes=clip.size_bytes,
        width=clip.width,
        height=clip.height,
        chapters=clip.chapters,
        chapters_text=youtube_chapters(clip.chapters),
        qc_report=clip.qc_report,
        render_settings=clip.render_settings,
        rejection_reason=clip.rejection_reason,
        has_file=clip.render_storage_key is not None,
        has_captions=bool(clip.captions),
        has_thumbnail=clip.thumbnail_storage_key is not None,
        thumbnail_text=clip.thumbnail_text,
        title_options=clip.title_options,
        description=clip.description,
        authenticity=clip.authenticity,
        contains_synthetic_media=clip.contains_synthetic_media,
        reviewed_at=clip.reviewed_at,
        last_job=ClipJobOut(
            id=job.id,
            status=job.status,
            progress=job.progress,
            started_at=job.started_at,
            created_at=job.created_at,
            error_message=job.error_message,
        )
        if job
        else None,
        created_at=clip.created_at,
        updated_at=clip.updated_at,
        publication=publication_out(publication),
    )


def _video_titles(db: Any, clips: list[Clip]) -> dict[uuid.UUID, str | None]:
    ids = {clip.source_video_id for clip in clips}
    if not ids:
        return {}
    rows = db.execute(select(SourceVideo.id, SourceVideo.title).where(SourceVideo.id.in_(ids)))
    return dict(rows.tuples().all())


@router.post("/discovery/candidates/{candidate_id}/render", status_code=status.HTTP_202_ACCEPTED)
def render_candidate(
    candidate_id: uuid.UUID, context: AdminWriter, request: Request, db: DbSession
) -> RenderJobOut:
    clip, job = editing.request_render(
        db, candidate_id, actor_id=context.user.id, ip=client_ip(request)
    )
    db.commit()
    try:
        jobs.enqueue(job)
    except Exception as exc:
        jobs.fail_job(db, job, "ENQUEUE_FAILED", "Falha ao enviar para a fila.")
        db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "A fila está indisponível. Tente de novo."
        ) from exc
    return RenderJobOut(clip_id=clip.id, job_id=job.id)


@router.get("/clips")
def list_clips(
    _: Authenticated,
    db: DbSession,
    status_filter: Annotated[ClipStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[ClipOut]:
    clips = editing.list_clips(db, status=status_filter, limit=limit)
    titles = _video_titles(db, clips)
    last = _last_jobs(db, [clip.id for clip in clips])
    publications = {
        item.clip_id: item
        for item in db.scalars(
            select(YouTubePublication).where(
                YouTubePublication.clip_id.in_([clip.id for clip in clips])
            )
        )
    }
    return [
        _to_out(
            clip,
            titles.get(clip.source_video_id),
            last.get(str(clip.id)),
            publications.get(clip.id),
        )
        for clip in clips
    ]


@router.get("/clips/{clip_id}")
def get_clip(clip_id: uuid.UUID, _: Authenticated, db: DbSession) -> ClipOut:
    clip = editing.get_clip(db, clip_id)
    titles = _video_titles(db, [clip])
    last = _last_jobs(db, [clip.id])
    return _to_out(
        clip,
        titles.get(clip.source_video_id),
        last.get(str(clip.id)),
        publishing.publication_for_clip(db, clip.id),
    )


@router.get("/clips/{clip_id}/video")
def clip_video(
    clip_id: uuid.UUID,
    _: Authenticated,
    db: DbSession,
    download: bool = False,
) -> FileResponse:
    """O MP4 final. Aceita pedidos por faixa de bytes, para o player avançar sem baixar tudo."""
    clip = editing.get_clip(db, clip_id)
    if clip.render_storage_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Este corte ainda não tem vídeo.")
    path = LocalStorage(get_settings().media_root).path_for(clip.render_storage_key)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "O arquivo do corte não foi encontrado.")
    filename = f"corte-{clip.id}-v{clip.version}.mp4"
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=filename,
        content_disposition_type="attachment" if download else "inline",
    )


CAPTION_TYPES = {"srt": "application/x-subrip", "vtt": "text/vtt"}


@router.get("/clips/{clip_id}/captions.{fmt}")
def clip_captions(
    clip_id: uuid.UUID,
    fmt: Literal["srt", "vtt"],
    _: Authenticated,
    db: DbSession,
    download: bool = False,
) -> FileResponse:
    """Legenda em arquivo, no tempo do vídeo final: VTT para o player, SRT para o YouTube."""
    clip = editing.get_clip(db, clip_id)
    key = clip.captions.get(fmt)
    if not key:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Este corte ainda não tem legenda.")
    path = LocalStorage(get_settings().media_root).path_for(key)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "O arquivo da legenda não foi encontrado.")
    return FileResponse(
        path,
        media_type=CAPTION_TYPES[fmt],
        filename=f"corte-{clip.id}-v{clip.version}.{fmt}",
        content_disposition_type="attachment" if download else "inline",
    )


@router.get("/clips/{clip_id}/thumbnail.jpg")
def clip_thumbnail(
    clip_id: uuid.UUID, _: Authenticated, db: DbSession, download: bool = False
) -> FileResponse:
    """A capa 1280x720, pronta para o upload no YouTube."""
    clip = editing.get_clip(db, clip_id)
    if clip.thumbnail_storage_key is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Este corte ainda não tem capa.")
    path = LocalStorage(get_settings().media_root).path_for(clip.thumbnail_storage_key)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "O arquivo da capa não foi encontrado.")
    return FileResponse(
        path,
        media_type="image/jpeg",
        filename=f"capa-{clip.id}-v{clip.version}.jpg",
        content_disposition_type="attachment" if download else "inline",
    )


class ApproveIn(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=5000)
    contains_synthetic_media: bool = False


class RejectIn(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


def _single(db: Any, clip: Clip) -> ClipOut:
    titles = _video_titles(db, [clip])
    last = _last_jobs(db, [clip.id])
    return _to_out(
        clip,
        titles.get(clip.source_video_id),
        last.get(str(clip.id)),
        publishing.publication_for_clip(db, clip.id),
    )


@router.post("/clips/{clip_id}/approve")
def approve_clip(
    clip_id: uuid.UUID, payload: ApproveIn, context: Writer, request: Request, db: DbSession
) -> ClipOut:
    """Revisor ou administrador: a aprovação humana que libera o corte para publicação."""
    clip = editing.approve_clip(
        db,
        clip_id,
        title=payload.title,
        description=payload.description,
        contains_synthetic_media=payload.contains_synthetic_media,
        actor_id=context.user.id,
        ip=client_ip(request),
    )
    db.commit()
    return _single(db, clip)


@router.post("/clips/{clip_id}/reject")
def reject_clip(
    clip_id: uuid.UUID, payload: RejectIn, context: Writer, request: Request, db: DbSession
) -> ClipOut:
    clip = editing.reject_clip(
        db, clip_id, reason=payload.reason, actor_id=context.user.id, ip=client_ip(request)
    )
    db.commit()
    return _single(db, clip)
