"""Conexão de canais do YouTube por OAuth e pedido de publicação (docs/adr/0016)."""

import uuid
from datetime import datetime
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from pydantic import AwareDatetime, BaseModel

from clipforge_api.dependencies import AdminReader, AdminWriter, Authenticated, DbSession, client_ip
from clipforge_core.config import get_settings
from clipforge_core.domain.catalog import CatalogError
from clipforge_core.domain.publishing import Privacy
from clipforge_core.services import channel_profiles, jobs, publishing
from clipforge_core.services.errors import ServiceError
from clipforge_youtube.publishing import YouTubePublisher, authorization_url

router = APIRouter()


def build_publisher() -> YouTubePublisher:
    settings = get_settings()
    assert settings.google_oauth_client_id and settings.google_oauth_client_secret
    return YouTubePublisher(
        client_id=settings.google_oauth_client_id,
        client_secret=settings.google_oauth_client_secret.get_secret_value(),
    )


class ChannelOut(BaseModel):
    id: uuid.UUID
    channel_external_id: str
    title: str
    channel_profile_id: uuid.UUID | None
    is_active: bool
    authorized_at: datetime


class StatusOut(BaseModel):
    configured: bool
    channels: list[ChannelOut]


class ConnectIn(BaseModel):
    profile_id: uuid.UUID


class ConnectOut(BaseModel):
    authorization_url: str


class PublishIn(BaseModel):
    privacy: Privacy = Privacy.PUBLIC
    publish_at: AwareDatetime | None = None


class PublishOut(BaseModel):
    publication_id: uuid.UUID
    job_id: uuid.UUID


@router.get("/youtube/status")
def youtube_status(_: Authenticated, db: DbSession) -> StatusOut:
    return StatusOut(
        configured=publishing.oauth_configured(),
        channels=[
            ChannelOut(
                id=channel.id,
                channel_external_id=channel.channel_external_id,
                title=channel.title,
                channel_profile_id=channel.channel_profile_id,
                is_active=channel.is_active,
                authorized_at=channel.authorized_at,
            )
            for channel in publishing.list_channels(db)
        ],
    )


@router.post("/youtube/connect")
def connect(payload: ConnectIn, context: AdminWriter, db: DbSession) -> ConnectOut:
    """Devolve o endereço do Google para autorizar o canal; o painel redireciona para ele."""
    if not publishing.oauth_configured():
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Configure o OAuth do Google (GOOGLE_OAUTH_* e TOKEN_ENCRYPTION_KEY) no .env.",
        )
    channel_profiles.ensure_exists(db, payload.profile_id)
    settings = get_settings()
    assert settings.google_oauth_client_id and settings.google_oauth_redirect_uri
    state = publishing.connection_state(payload.profile_id, context.user.id)
    return ConnectOut(
        authorization_url=authorization_url(
            client_id=settings.google_oauth_client_id,
            redirect_uri=settings.google_oauth_redirect_uri,
            state=state,
        )
    )


def _back_to_profiles(result: str, message: str | None = None) -> RedirectResponse:
    query = {"youtube": result, **({"mensagem": message} if message else {})}
    return RedirectResponse(f"/perfis?{urlencode(query)}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/youtube/callback")
def callback(
    request: Request,
    context: AdminReader,
    db: DbSession,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """Volta do Google. O estado assinado prova que este usuário iniciou a conexão."""
    if error or not code or not state:
        return _back_to_profiles("erro", "A autorização foi cancelada no Google.")
    try:
        connection = publishing.read_connection_state(state, actor_id=context.user.id)
        settings = get_settings()
        assert settings.google_oauth_redirect_uri
        publisher = build_publisher()
        try:
            tokens = publisher.exchange_code(code, redirect_uri=settings.google_oauth_redirect_uri)
            if not tokens.refresh_token:
                return _back_to_profiles(
                    "erro", "O Google não devolveu o token de renovação. Tente de novo."
                )
            channel = publisher.my_channel(tokens.access_token)
        finally:
            publisher.close()
        publishing.connect_channel(
            db,
            profile_id=connection.profile_id,
            channel_external_id=channel.channel_id,
            title=channel.title,
            refresh_token=tokens.refresh_token,
            scopes=list(tokens.scopes),
            actor_id=context.user.id,
            ip=client_ip(request),
        )
        db.commit()
    except (ServiceError, CatalogError) as exc:
        db.rollback()
        return _back_to_profiles("erro", exc.message)
    return _back_to_profiles("conectado")


@router.post("/clips/{clip_id}/publish", status_code=status.HTTP_202_ACCEPTED)
def publish_clip(
    clip_id: uuid.UUID, payload: PublishIn, context: AdminWriter, request: Request, db: DbSession
) -> PublishOut:
    publication, job = publishing.request_publication(
        db,
        clip_id,
        privacy=payload.privacy,
        publish_at=payload.publish_at,
        actor_id=context.user.id,
        ip=client_ip(request),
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
    return PublishOut(publication_id=publication.id, job_id=job.id)
