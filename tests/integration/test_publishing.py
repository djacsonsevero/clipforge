"""Publicação no YouTube com o Google simulado: conexão, envio, cota e revogação (docs/adr/0016)."""

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select

from clipforge_api.routers import youtube as youtube_router
from clipforge_core.config import get_settings
from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.enums import UserRole
from clipforge_core.models import ApiQuotaUsage, ProcessingJob, YouTubeChannel, YouTubePublication
from clipforge_core.services import publishing
from clipforge_core.services.quota import YOUTUBE_UPLOADS_PROVIDER, youtube_quota_day
from clipforge_worker.runner import run_job
from clipforge_worker.tasks import publishing as publishing_tasks
from clipforge_youtube.publishing import ChannelInfo, RevokedAuthorizationError, Tokens
from tests.integration.test_clip_selection import FakeTask
from tests.integration.test_editing import (  # noqa: F401 (fixtures)
    analyzed_candidate,
    clip_row,
    enqueued,
    media_root,
    pipeline,
    run_all,
)

pytestmark = pytest.mark.integration

REDIRECT = "https://app.example/api/v1/youtube/callback"


class FakeGoogle:
    """O lado da API: troca do código e canal da conta autorizada."""

    def exchange_code(self, code: str, *, redirect_uri: str) -> Tokens:
        assert redirect_uri == REDIRECT
        return Tokens(
            "acesso", "renovacao-secreta", ("https://www.googleapis.com/auth/youtube.force-ssl",)
        )

    def my_channel(self, access_token: str) -> ChannelInfo:
        return ChannelInfo("UCentreplanos", "Entre Planos")

    def close(self) -> None:
        pass


class FakeUploader:
    """O lado do worker: registra cada envio."""

    def __init__(self, *, revoked: bool = False) -> None:
        self.revoked = revoked
        self.calls: list[str] = []

    def access_token(self, refresh_token: str) -> str:
        if self.revoked:
            raise RevokedAuthorizationError("O YouTube recusou a autorização do canal.")
        assert refresh_token == "renovacao-secreta"
        return "acesso"

    def start_upload(self, token: str, metadata: dict[str, Any], size: int) -> str:
        self.calls.append("start")
        self.metadata = metadata
        return "https://upload.example/sessao"

    def upload(self, token: str, session_uri: str, path: Path, **_: Any) -> dict[str, Any]:
        self.calls.append("upload")
        assert path.stat().st_size > 0
        return {"id": "vid123", "status": {"privacyStatus": "public"}}

    def set_thumbnail(self, token: str, video_id: str, path: Path) -> None:
        self.calls.append("thumbnail")

    def insert_caption(self, token: str, video_id: str, path: Path, **_: Any) -> None:
        self.calls.append("caption")

    def close(self) -> None:
        pass


@pytest.fixture
def admin(login: Callable[..., TestClient]) -> TestClient:
    return login(UserRole.ADMIN)


@pytest.fixture(autouse=True)
def oauth(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "cliente")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "segredo")
    monkeypatch.setenv("GOOGLE_OAUTH_REDIRECT_URI", REDIRECT)
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    monkeypatch.setattr(youtube_router, "build_publisher", FakeGoogle)
    yield
    get_settings.cache_clear()


def connect_profile(client: TestClient) -> str:
    profile = client.post(
        "/api/v1/channel-profiles",
        json={
            "name": f"Entre Planos {uuid.uuid4().hex[:6]}",
            "niche": "relatos",
            "is_default": True,
        },
    ).json()["id"]
    started = client.post("/api/v1/youtube/connect", json={"profile_id": profile})
    assert started.status_code == 200, started.text
    query = parse_qs(urlsplit(started.json()["authorization_url"]).query)
    assert query["client_id"] == ["cliente"]
    back = client.get(
        "/api/v1/youtube/callback",
        params={"code": "codigo", "state": query["state"][0]},
        follow_redirects=False,
    )
    assert back.status_code == 303
    assert back.headers["location"] == "/perfis?youtube=conectado"
    return str(profile)


def approved_clip(client: TestClient, sent: list[ProcessingJob], tmp_path: Path) -> str:
    _, candidate_id = analyzed_candidate(client, sent, tmp_path)
    clip_id = client.post(f"/api/v1/discovery/candidates/{candidate_id}/render").json()["clip_id"]
    run_all(sent)
    approved = client.post(
        f"/api/v1/clips/{clip_id}/approve",
        json={"title": "Um pastor e uma decisão", "description": "Descrição revisada."},
    )
    assert approved.status_code == 200, approved.text
    return str(clip_id)


def publish(
    client: TestClient, clip_id: str, sent: list[ProcessingJob], **body: Any
) -> ProcessingJob:
    response = client.post(f"/api/v1/clips/{clip_id}/publish", json=body)
    assert response.status_code == 202, response.text
    job = sent.pop()
    assert job.queue == "publish"
    return job


def run_publish(
    job: ProcessingJob, uploader: FakeUploader, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(publishing_tasks, "build_publisher", lambda: uploader)
    run_job(FakeTask(), str(job.id), publishing_tasks.publish_work)


def publication_of(clip_id: str) -> YouTubePublication:
    with get_session_factory()() as session:
        row = publishing.publication_for_clip(session, uuid.UUID(clip_id))
        assert row is not None
        return row


def test_connected_channel_receives_the_approved_clip(
    admin: TestClient,
    enqueued: list[ProcessingJob],  # noqa: F811
    pipeline: Any,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connect_profile(admin)
    with get_session_factory()() as session:
        channel = session.scalar(
            select(YouTubeChannel).where(YouTubeChannel.channel_external_id == "UCentreplanos")
        )
        assert channel is not None
        assert "renovacao-secreta" not in channel.encrypted_refresh_token

    clip_id = approved_clip(admin, enqueued, tmp_path)
    job = publish(admin, clip_id, enqueued, privacy="unlisted")
    assert clip_row(clip_id).status == "SCHEDULED"
    uploader = FakeUploader()
    run_publish(job, uploader, monkeypatch)

    assert uploader.calls == ["start", "upload", "thumbnail", "caption"]
    assert uploader.metadata["snippet"]["title"] == "Um pastor e uma decisão"
    assert uploader.metadata["status"]["privacyStatus"] == "unlisted"
    publication = publication_of(clip_id)
    assert publication.status == "PUBLISHED"
    assert publication.youtube_video_id == "vid123"
    assert publication.thumbnail_set and publication.captions_set
    assert publication.permission_snapshot is not None
    assert publication.permission_snapshot["allowed"] is True
    assert clip_row(clip_id).status == "PUBLISHED"
    clip = admin.get(f"/api/v1/clips/{clip_id}").json()
    assert clip["publication"]["url"] == "https://www.youtube.com/watch?v=vid123"
    # Publicado uma vez, não sobe de novo.
    assert admin.post(f"/api/v1/clips/{clip_id}/publish", json={}).status_code == 409


def test_publication_waits_for_quota_and_resumes(
    admin: TestClient,
    enqueued: list[ProcessingJob],  # noqa: F811
    pipeline: Any,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connect_profile(admin)
    clip_id = approved_clip(admin, enqueued, tmp_path)
    job = publish(admin, clip_id, enqueued)
    with get_session_factory()() as session:
        session.merge(
            ApiQuotaUsage(
                provider=YOUTUBE_UPLOADS_PROVIDER,
                usage_date=youtube_quota_day(datetime.now(UTC)),
                units=100,
                calls=100,
            )
        )
        session.commit()
    uploader = FakeUploader()
    run_publish(job, uploader, monkeypatch)
    assert uploader.calls == []
    assert publication_of(clip_id).status == "WAITING_QUOTA"
    assert clip_row(clip_id).status == "SCHEDULED"
    with get_session_factory()() as session:
        resumed = publishing.dispatch_waiting(session)
        session.commit()
        assert [item.entity_id for item in resumed] == [str(publication_of(clip_id).id)]


def test_revoked_authorization_fails_and_returns_the_clip(
    admin: TestClient,
    enqueued: list[ProcessingJob],  # noqa: F811
    pipeline: Any,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connect_profile(admin)
    clip_id = approved_clip(admin, enqueued, tmp_path)
    job = publish(admin, clip_id, enqueued)
    run_publish(job, FakeUploader(revoked=True), monkeypatch)
    publication = publication_of(clip_id)
    assert publication.status == "FAILED"
    assert "autorização" in (publication.error_message or "")
    assert clip_row(clip_id).status == "APPROVED"
    with get_session_factory()() as session:
        channel = session.get(YouTubeChannel, publication.youtube_channel_id)
        assert channel is not None and channel.is_active is False


def test_publication_rules(admin: TestClient, login: Callable[..., TestClient]) -> None:
    other = login(UserRole.ADMIN)
    profile = admin.post(
        "/api/v1/channel-profiles", json={"name": f"P {uuid.uuid4().hex[:6]}", "niche": "n"}
    ).json()["id"]
    started = admin.post("/api/v1/youtube/connect", json={"profile_id": profile}).json()
    state = parse_qs(urlsplit(started["authorization_url"]).query)["state"][0]
    # O estado é de quem iniciou: outro administrador não conclui a conexão.
    back = other.get(
        "/api/v1/youtube/callback", params={"code": "c", "state": state}, follow_redirects=False
    )
    assert back.headers["location"].startswith("/perfis?youtube=erro")
    reviewer = login(UserRole.REVIEWER)
    assert reviewer.post("/api/v1/youtube/connect", json={"profile_id": profile}).status_code == 403
    assert admin.post(f"/api/v1/clips/{uuid.uuid4()}/publish", json={}).status_code == 404
    status = admin.get("/api/v1/youtube/status").json()
    assert status["configured"] is True
