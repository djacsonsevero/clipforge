"""Envio dos cortes aprovados ao YouTube. As regras ficam em clipforge_core.services.publishing.

Cada etapa é gravada assim que termina (sessão de envio, vídeo criado, capa, legenda): se o job
cair, a nova tentativa continua de onde parou e nunca envia o mesmo vídeo duas vezes.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.orm import Session

from clipforge_core.config import get_settings
from clipforge_core.domain.catalog import QuotaExhaustedError
from clipforge_core.domain.publishing import (
    CAPTION_UNITS,
    THUMBNAIL_UNITS,
    UPLOADS_PER_DAY,
    Privacy,
    PublicationStatus,
    video_resource,
)
from clipforge_core.models import ProcessingJob
from clipforge_core.queue import celery_app
from clipforge_core.services import jobs, publishing
from clipforge_core.services.discovery import check_video_usage
from clipforge_core.services.quota import YOUTUBE_UPLOADS_PROVIDER, reserve_units
from clipforge_worker.runner import WorkResult, run_job
from clipforge_worker.tasks.media import build_storage
from clipforge_youtube.publishing import (
    RevokedAuthorizationError,
    UploadSessionExpiredError,
    YouTubePublisher,
)

logger = structlog.get_logger(__name__)


def build_publisher() -> YouTubePublisher | None:
    settings = get_settings()
    if not publishing.oauth_configured():
        return None
    assert settings.google_oauth_client_id and settings.google_oauth_client_secret
    return YouTubePublisher(
        client_id=settings.google_oauth_client_id,
        client_secret=settings.google_oauth_client_secret.get_secret_value(),
    )


def _reserve(session: Session, *, units: int, budget: int, provider: str | None = None) -> None:
    kwargs: dict[str, Any] = {"provider": provider} if provider else {}
    if not reserve_units(session, units=units, budget=budget, now=datetime.now(UTC), **kwargs):
        raise QuotaExhaustedError("A cota diária do YouTube acabou.")
    session.commit()


def _wait_for_quota(session: Session, publication_id: uuid.UUID) -> WorkResult:
    context = publishing.load_context(session, publication_id)
    context.publication.status = PublicationStatus.WAITING_QUOTA.value
    context.publication.error_message = "Aguardando a cota do YouTube renovar."
    return WorkResult({"waiting_quota": True}, skipped_reason=publishing.QUOTA_REASON)


def publish_work(session: Session, job: ProcessingJob) -> WorkResult:
    publication_id = uuid.UUID(str(job.entity_id))
    context = publishing.load_context(session, publication_id)
    if context.publication.status == PublicationStatus.PUBLISHED.value:
        return WorkResult({"already_published": True})
    decision = check_video_usage(session, context.video.id)
    if not decision.allowed:
        reason = decision.reason.value if decision.reason else "NOT_ALLOWED"
        publishing.give_up(session, publication_id, "A permissão do vídeo não está mais válida.")
        return WorkResult({"blocked_by_gate": reason}, skipped_reason=reason)
    clip = context.clip
    if not (clip.qc_report or {}).get("passed") or clip.render_storage_key is None:
        publishing.give_up(session, publication_id, "O corte não passou na checagem técnica.")
        return WorkResult({"qc_failed": True}, skipped_reason="QC_FAILED")
    publisher = build_publisher()
    if publisher is None:
        return WorkResult({}, skipped_reason=publishing.NOT_CONFIGURED_REASON)

    settings = get_settings()
    storage = build_storage()
    publication = context.publication
    publication.status = PublicationStatus.UPLOADING.value
    publication.permission_snapshot = publishing.permission_snapshot(session, context.video)
    session.commit()
    report = jobs.ProgressReporter(job.id)
    try:
        token = publisher.access_token(publishing.refresh_token_of(context.channel))
        if publication.youtube_video_id is None:
            if publication.upload_session_uri is None:
                _reserve(
                    session,
                    units=1,
                    budget=UPLOADS_PER_DAY,
                    provider=YOUTUBE_UPLOADS_PROVIDER,
                )
                metadata = video_resource(
                    title=clip.title,
                    description=clip.description or "",
                    category_id=settings.youtube_category_id,
                    language="pt-BR",
                    privacy=Privacy(publication.privacy_status or Privacy.PUBLIC.value),
                    publish_at=publication.publish_at,
                    contains_synthetic_media=clip.contains_synthetic_media,
                )
                path = storage.path_for(clip.render_storage_key)
                publication.upload_session_uri = publisher.start_upload(
                    token, metadata, path.stat().st_size
                )
                session.commit()
            resource = publisher.upload(
                token,
                publication.upload_session_uri or "",
                storage.path_for(clip.render_storage_key),
                on_progress=lambda fraction: report(fraction * 0.9),
            )
            publishing.mark_uploaded(session, publication, resource)
            session.commit()
        video_id = publication.youtube_video_id or ""
        if not publication.thumbnail_set and clip.thumbnail_storage_key:
            _reserve(session, units=THUMBNAIL_UNITS, budget=settings.youtube_quota_daily_limit)
            publisher.set_thumbnail(token, video_id, storage.path_for(clip.thumbnail_storage_key))
            publication.thumbnail_set = True
            session.commit()
        srt = (clip.captions or {}).get("srt")
        if not publication.captions_set and srt:
            _reserve(session, units=CAPTION_UNITS, budget=settings.youtube_quota_daily_limit)
            publisher.insert_caption(
                token, video_id, storage.path_for(srt), language="pt-BR", name="Português"
            )
            publication.captions_set = True
            session.commit()
    except QuotaExhaustedError:
        session.rollback()
        return _wait_for_quota(session, publication_id)
    except UploadSessionExpiredError:
        # A sessão expirou no Google: a próxima tentativa abre outra e envia do começo.
        session.rollback()
        publishing.load_context(session, publication_id).publication.upload_session_uri = None
        session.commit()
        raise
    except RevokedAuthorizationError:
        session.rollback()
        publishing.deactivate_channel(session, context.channel.id)
        session.commit()
        raise
    finally:
        publisher.close()

    context = publishing.load_context(session, publication_id)
    publishing.finish(session, context)
    return WorkResult(
        {
            "youtube_video_id": context.publication.youtube_video_id,
            "privacy_status": context.publication.privacy_status,
            "publish_at": context.publication.publish_at.isoformat()
            if context.publication.publish_at
            else None,
            "thumbnail_set": context.publication.thumbnail_set,
            "captions_set": context.publication.captions_set,
        }
    )


@celery_app.task(
    bind=True,
    name=publishing.PUBLISH_JOB,
    soft_time_limit=publishing.PUBLISH_TIMEOUT_SECONDS,
    time_limit=publishing.PUBLISH_TIMEOUT_SECONDS + 120,
)
def publish(self: Any, job_id: str) -> None:
    run_job(self, job_id, publish_work)
