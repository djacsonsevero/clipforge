"""Publicação dos cortes aprovados no YouTube (docs/adr/0016).

O adaptador HTTP fica em packages/youtube; aqui ficam as regras, o estado e a auditoria.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from clipforge_core import security
from clipforge_core.config import get_settings
from clipforge_core.domain.clip_state import advance_clip
from clipforge_core.domain.enums import ClipStatus
from clipforge_core.domain.publishing import (
    Privacy,
    PublicationStatus,
    ScheduleError,
    check_schedule,
)
from clipforge_core.models import (
    Clip,
    ProcessingJob,
    SourceVideo,
    YouTubeChannel,
    YouTubePublication,
)
from clipforge_core.queue import QueueName
from clipforge_core.services import jobs
from clipforge_core.services.audit import record_audit
from clipforge_core.services.discovery import check_video_usage
from clipforge_core.services.errors import ConflictError, InvalidInputError, NotFoundError

PUBLISH_JOB = "youtube.publish"
PUBLISH_TIMEOUT_SECONDS = 3 * 3600
PUBLISH_MAX_ATTEMPTS = 5
RESUME_PER_TICK = 5
NOT_CONFIGURED_REASON = "OAUTH_NOT_CONFIGURED"
QUOTA_REASON = "QUOTA_EXHAUSTED"


def oauth_configured() -> bool:
    settings = get_settings()
    return all(
        (
            settings.google_oauth_client_id,
            settings.google_oauth_client_secret,
            settings.google_oauth_redirect_uri,
            settings.token_encryption_key,
        )
    )


# Conexão do canal


def connection_state(profile_id: uuid.UUID, actor_id: uuid.UUID) -> str:
    return security.sign_state({"p": str(profile_id), "u": str(actor_id)})


@dataclass(frozen=True)
class ConnectionRequest:
    profile_id: uuid.UUID
    actor_id: uuid.UUID


def read_connection_state(state: str, *, actor_id: uuid.UUID) -> ConnectionRequest:
    """O estado precisa ser válido, recente e do mesmo usuário que iniciou a conexão."""
    try:
        data = security.read_state(state)
    except security.InvalidStateError as exc:
        raise InvalidInputError(str(exc)) from exc
    if data.get("u") != str(actor_id):
        raise InvalidInputError("A conexão foi iniciada por outro usuário.")
    return ConnectionRequest(profile_id=uuid.UUID(str(data["p"])), actor_id=actor_id)


def connect_channel(
    session: Session,
    *,
    profile_id: uuid.UUID,
    channel_external_id: str,
    title: str,
    refresh_token: str,
    scopes: list[str],
    actor_id: uuid.UUID,
    ip: str | None,
) -> YouTubeChannel:
    """Liga o canal ao perfil. Um perfil tem um canal; reconectar troca o token cifrado."""
    channel = session.scalar(
        select(YouTubeChannel).where(YouTubeChannel.channel_external_id == channel_external_id)
    )
    # O perfil deixa de apontar para o canal antigo, se havia outro.
    session.execute(
        update(YouTubeChannel)
        .where(
            YouTubeChannel.channel_profile_id == profile_id,
            YouTubeChannel.channel_external_id != channel_external_id,
        )
        .values(channel_profile_id=None)
    )
    if channel is None:
        channel = YouTubeChannel(id=uuid.uuid4(), channel_external_id=channel_external_id)
        session.add(channel)
    channel.title = title
    channel.encrypted_refresh_token = security.encrypt(refresh_token)
    channel.scopes = scopes
    channel.authorized_at = datetime.now(UTC)
    channel.channel_profile_id = profile_id
    channel.is_active = True
    channel.created_by = channel.created_by or actor_id
    session.flush()
    record_audit(
        session,
        action="youtube.channel_connected",
        actor_id=actor_id,
        entity_type="youtube_channel",
        entity_id=channel.id,
        after={"channel": channel_external_id, "title": title, "profile_id": str(profile_id)},
        ip=ip,
    )
    return channel


def list_channels(session: Session) -> list[YouTubeChannel]:
    return list(session.scalars(select(YouTubeChannel).order_by(YouTubeChannel.title)))


def refresh_token_of(channel: YouTubeChannel) -> str:
    return security.decrypt(channel.encrypted_refresh_token)


def deactivate_channel(session: Session, channel_id: uuid.UUID) -> None:
    """Autorização revogada no Google: o canal precisa ser conectado de novo."""
    session.execute(
        update(YouTubeChannel).where(YouTubeChannel.id == channel_id).values(is_active=False)
    )


# Pedido de publicação


def _publish_job(session: Session, publication: YouTubePublication, slot: str) -> ProcessingJob:
    job = jobs.create_job(
        session,
        job_type=PUBLISH_JOB,
        queue=QueueName.PUBLISH.value,
        idempotency_key=f"{PUBLISH_JOB}:{publication.id}:{slot}",
        timeout_seconds=PUBLISH_TIMEOUT_SECONDS,
        max_attempts=PUBLISH_MAX_ATTEMPTS,
        entity_type="publication",
        entity_id=str(publication.id),
    )
    assert job is not None
    return job


def request_publication(
    session: Session,
    clip_id: uuid.UUID,
    *,
    privacy: Privacy,
    publish_at: datetime | None,
    actor_id: uuid.UUID,
    ip: str | None,
    now: datetime | None = None,
) -> tuple[YouTubePublication, ProcessingJob]:
    clip = session.scalar(select(Clip).where(Clip.id == clip_id).with_for_update())
    if clip is None:
        raise NotFoundError("Corte não encontrado.")
    if clip.status != ClipStatus.APPROVED.value:
        raise ConflictError("Só um corte aprovado na revisão pode ser publicado.")
    if not oauth_configured():
        raise ConflictError("A publicação no YouTube não está configurada (OAuth do Google).")
    channel = session.scalar(
        select(YouTubeChannel).where(
            YouTubeChannel.channel_profile_id == clip.channel_profile_id,
            YouTubeChannel.is_active,
        )
    )
    if channel is None:
        raise ConflictError("Conecte um canal do YouTube ao perfil deste corte.")
    if not check_video_usage(session, clip.source_video_id).allowed:
        raise ConflictError("Este vídeo deixou de estar liberado para uso.")
    try:
        check_schedule(publish_at, now=now or datetime.now(UTC))
    except ScheduleError as exc:
        raise InvalidInputError(str(exc)) from exc

    publication = session.scalar(
        select(YouTubePublication).where(YouTubePublication.clip_id == clip.id)
    )
    if publication is None:
        publication = YouTubePublication(
            id=uuid.uuid4(),
            clip_id=clip.id,
            upload_key=f"{clip.id}:v{clip.version}",
            created_by=actor_id,
        )
        session.add(publication)
    elif publication.status == PublicationStatus.PUBLISHED.value:
        raise ConflictError("Este corte já foi publicado.")
    publication.youtube_channel_id = channel.id
    publication.status = PublicationStatus.QUEUED.value
    publication.publish_at = publish_at
    publication.privacy_status = Privacy.PRIVATE.value if publish_at else privacy.value
    publication.error_message = None
    clip.status = advance_clip(ClipStatus.APPROVED, ClipStatus.SCHEDULED).value
    session.flush()
    job = _publish_job(session, publication, f"pedido:{uuid.uuid4().hex}")
    record_audit(
        session,
        action="clip.publication_requested",
        actor_id=actor_id,
        entity_type="clip",
        entity_id=clip.id,
        after={
            "channel": channel.channel_external_id,
            "privacy": publication.privacy_status,
            "publish_at": publish_at.isoformat() if publish_at else None,
            "job_id": str(job.id),
        },
        ip=ip,
    )
    return publication, job


# Etapas do envio, chamadas pelo worker


@dataclass(frozen=True)
class PublishContext:
    publication: YouTubePublication
    clip: Clip
    channel: YouTubeChannel
    video: SourceVideo


def load_context(session: Session, publication_id: uuid.UUID) -> PublishContext:
    publication = session.get(YouTubePublication, publication_id)
    if publication is None:
        raise NotFoundError("Publicação não encontrada.")
    clip = session.get(Clip, publication.clip_id)
    channel = session.get(YouTubeChannel, publication.youtube_channel_id)
    assert clip is not None and channel is not None
    video = session.get(SourceVideo, clip.source_video_id)
    assert video is not None
    return PublishContext(publication, clip, channel, video)


def permission_snapshot(session: Session, video: SourceVideo) -> dict[str, Any]:
    decision = check_video_usage(session, video.id)
    return {
        "allowed": decision.allowed,
        "license_type": video.license_type,
        "permission_id": video.permission_id,
        "permission_reference": video.permission_reference,
        "checked_at": datetime.now(UTC).isoformat(),
    }


def mark_uploaded(
    session: Session, publication: YouTubePublication, resource: dict[str, Any]
) -> None:
    publication.youtube_video_id = str(resource["id"])
    publication.privacy_status = str(
        resource.get("status", {}).get("privacyStatus") or publication.privacy_status
    )
    publication.uploaded_at = datetime.now(UTC)
    publication.upload_session_uri = None


def finish(session: Session, context: PublishContext) -> None:
    context.publication.status = PublicationStatus.PUBLISHED.value
    context.publication.error_message = None
    clip = session.scalar(select(Clip).where(Clip.id == context.clip.id).with_for_update())
    assert clip is not None
    if clip.status == ClipStatus.SCHEDULED.value:
        clip.status = advance_clip(ClipStatus.SCHEDULED, ClipStatus.PUBLISHED).value


def give_up(session: Session, publication_id: uuid.UUID, message: str) -> None:
    """Falha definitiva: a publicação registra o motivo e o corte volta a aprovado."""
    publication = session.get(YouTubePublication, publication_id)
    if publication is None:
        return
    publication.status = PublicationStatus.FAILED.value
    publication.error_message = message
    session.execute(
        update(Clip)
        .where(Clip.id == publication.clip_id, Clip.status == ClipStatus.SCHEDULED.value)
        .values(status=ClipStatus.APPROVED.value)
    )


def dispatch_waiting(session: Session, *, now: datetime | None = None) -> list[ProcessingJob]:
    """Retoma, uma vez por hora, as publicações que pararam por falta de cota."""
    moment = now or datetime.now(UTC)
    waiting = session.scalars(
        select(YouTubePublication)
        .where(YouTubePublication.status == PublicationStatus.WAITING_QUOTA.value)
        .order_by(YouTubePublication.updated_at)
        .limit(RESUME_PER_TICK)
    ).all()
    created = []
    for publication in waiting:
        if jobs.has_active_job(session, PUBLISH_JOB, str(publication.id)):
            continue
        job = jobs.create_job(
            session,
            job_type=PUBLISH_JOB,
            queue=QueueName.PUBLISH.value,
            idempotency_key=f"{PUBLISH_JOB}:{publication.id}:retomada:{moment:%Y-%m-%dT%H}",
            timeout_seconds=PUBLISH_TIMEOUT_SECONDS,
            max_attempts=PUBLISH_MAX_ATTEMPTS,
            entity_type="publication",
            entity_id=str(publication.id),
        )
        if job is not None:
            created.append(job)
    return created


def publication_for_clip(session: Session, clip_id: uuid.UUID) -> YouTubePublication | None:
    return session.scalar(select(YouTubePublication).where(YouTubePublication.clip_id == clip_id))
