"""Adaptador de publicação no YouTube, com HTTP simulado: nada sai da máquina."""

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from cryptography.fernet import Fernet

from clipforge_core import security
from clipforge_core.config import get_settings
from clipforge_core.domain.catalog import QuotaExhaustedError
from clipforge_core.domain.publishing import (
    Privacy,
    ScheduleError,
    check_schedule,
    video_resource,
)
from clipforge_youtube.publishing import (
    RevokedAuthorizationError,
    UploadSessionExpiredError,
    YouTubePublisher,
    authorization_url,
)

SESSION = "https://upload.example/sessao"
Handler = Callable[[httpx2.Request], httpx2.Response]


def publisher(handler: Handler) -> YouTubePublisher:
    return YouTubePublisher(
        client_id="cliente", client_secret="segredo", transport=httpx2.MockTransport(handler)
    )


@pytest.fixture
def encryption_key(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


# OAuth


def test_authorization_url_asks_for_offline_access() -> None:
    url = authorization_url(client_id="cliente", redirect_uri="https://app/cb", state="abc")
    query = parse_qs(urlsplit(url).query)
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["scope"] == ["https://www.googleapis.com/auth/youtube.force-ssl"]
    assert query["state"] == ["abc"]


def test_code_exchange_and_revoked_grant() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        form = parse_qs(request.content.decode())
        if form["grant_type"] == ["authorization_code"]:
            return httpx2.Response(
                200, json={"access_token": "a", "refresh_token": "r", "scope": "s1 s2"}
            )
        return httpx2.Response(400, json={"error": "invalid_grant"})

    client = publisher(handler)
    tokens = client.exchange_code("codigo", redirect_uri="https://app/cb")
    assert (tokens.access_token, tokens.refresh_token, tokens.scopes) == ("a", "r", ("s1", "s2"))
    with pytest.raises(RevokedAuthorizationError):
        client.access_token("revogado")


# Envio retomável


def test_start_upload_returns_the_session(tmp_path: Path) -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, headers={"Location": SESSION})

    assert publisher(handler).start_upload("token", {"snippet": {"title": "t"}}, 1234) == SESSION
    request = seen[0]
    assert request.headers["X-Upload-Content-Length"] == "1234"
    assert request.headers["X-Upload-Content-Type"] == "video/mp4"
    assert request.url.params["uploadType"] == "resumable"
    assert json.loads(request.content)["snippet"]["title"] == "t"


def test_upload_resumes_from_what_youtube_already_has(tmp_path: Path) -> None:
    video = tmp_path / "corte.mp4"
    video.write_bytes(b"x" * 1000)
    ranges: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        ranges.append(request.headers["Content-Range"])
        if request.headers["Content-Range"] == "bytes */1000":
            return httpx2.Response(308, headers={"Range": "bytes=0-399"})
        return httpx2.Response(201, json={"id": "abc123", "status": {"privacyStatus": "public"}})

    progress: list[float] = []
    resource = publisher(handler).upload("token", SESSION, video, on_progress=progress.append)
    assert resource["id"] == "abc123"
    assert ranges == ["bytes */1000", "bytes 400-999/1000"]
    assert progress[-1] == 1.0


def test_finished_upload_is_not_sent_again(tmp_path: Path) -> None:
    video = tmp_path / "corte.mp4"
    video.write_bytes(b"x" * 10)
    calls: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request.headers["Content-Range"])
        return httpx2.Response(200, json={"id": "pronto"})

    assert publisher(handler).upload("token", SESSION, video)["id"] == "pronto"
    assert calls == ["bytes */10"]


def test_expired_session_and_quota_errors(tmp_path: Path) -> None:
    video = tmp_path / "corte.mp4"
    video.write_bytes(b"x")
    with pytest.raises(UploadSessionExpiredError):
        publisher(lambda _: httpx2.Response(404)).upload("token", SESSION, video)
    quota = httpx2.Response(403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}})
    with pytest.raises(QuotaExhaustedError):
        publisher(lambda _: quota).start_upload("token", {}, 1)


def test_caption_upload_sends_snippet_and_file(tmp_path: Path) -> None:
    srt = tmp_path / "corte.srt"
    srt.write_text("1\n00:00:07,000 --> 00:00:09,000\nOlá\n", encoding="utf-8")
    bodies: list[bytes] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        bodies.append(request.content)
        return httpx2.Response(200, json={"id": "legenda"})

    publisher(handler).insert_caption("token", "abc123", srt, language="pt-BR", name="Português")
    body = bodies[0].decode()
    assert '"videoId": "abc123"' in body
    assert '"language": "pt-BR"' in body
    assert "00:00:07,000" in body


# Regras e criptografia


def test_scheduled_video_goes_up_private_with_publish_at() -> None:
    when = datetime(2027, 1, 10, 15, tzinfo=UTC)
    resource = video_resource(
        title="t",
        description="d",
        category_id="22",
        language="pt-BR",
        privacy=Privacy.PUBLIC,
        publish_at=when,
        contains_synthetic_media=True,
    )
    assert resource["status"] == {
        "privacyStatus": "private",
        "selfDeclaredMadeForKids": False,
        "containsSyntheticMedia": True,
        "publishAt": "2027-01-10T15:00:00Z",
    }


def test_schedule_needs_lead_time() -> None:
    now = datetime(2027, 1, 1, tzinfo=UTC)
    check_schedule(None, now=now)
    check_schedule(now + timedelta(hours=1), now=now)
    with pytest.raises(ScheduleError):
        check_schedule(now + timedelta(minutes=5), now=now)
    with pytest.raises(ScheduleError):
        check_schedule(now + timedelta(days=400), now=now)


@pytest.mark.usefixtures("encryption_key")
def test_tokens_are_encrypted_and_state_is_signed() -> None:
    secret = security.encrypt("token-de-renovacao")
    assert "token-de-renovacao" not in secret
    assert security.decrypt(secret) == "token-de-renovacao"
    state = security.sign_state({"p": "perfil", "u": "usuario"}, now=1000.0)
    assert security.read_state(state, now=1100.0)["p"] == "perfil"
    with pytest.raises(security.InvalidStateError):
        security.read_state(state[:-2] + "xx", now=1100.0)
    with pytest.raises(security.InvalidStateError):
        security.read_state(state, now=1000.0 + security.STATE_MAX_AGE_SECONDS + 1)
