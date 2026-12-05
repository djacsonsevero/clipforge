"""Publicação no YouTube: OAuth, envio retomável, capa e legenda (docs/adr/0016).

Só HTTP, sem SDK do Google, para o transporte poder ser trocado por um simulado nos testes.
As mensagens de erro vão para o painel: nunca levam token, URL de sessão ou resposta crua.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx2

from clipforge_core.domain.catalog import (
    CatalogPermanentError,
    CatalogTransientError,
    QuotaExhaustedError,
)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 (endereço, não segredo)
API_URL = "https://www.googleapis.com/youtube/v3"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3"
# Cobre envio de vídeo, capa e legenda; a legenda não aceita só `youtube.upload`.
SCOPES = ("https://www.googleapis.com/auth/youtube.force-ssl",)
TIMEOUT = httpx2.Timeout(60.0, connect=15.0)
# Partes de 32 MiB: múltiplo de 256 KiB, como o protocolo exige.
CHUNK_BYTES = 32 * 1024 * 1024
QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded", "rateLimitExceeded"}

REVOKED_MESSAGE = "O YouTube recusou a autorização do canal. Conecte o canal de novo."
QUOTA_MESSAGE = "A cota do YouTube acabou; o envio volta depois da meia-noite do Pacífico."
TRANSIENT_MESSAGE = "O YouTube não respondeu agora. O envio será repetido."
REJECTED_MESSAGE = "O YouTube recusou o pedido."
EXPIRED_SESSION_MESSAGE = "A sessão de envio expirou; o envio recomeça do início."


class RevokedAuthorizationError(CatalogPermanentError):
    pass


class UploadSessionExpiredError(CatalogTransientError):
    pass


def _reasons(response: httpx2.Response) -> set[str]:
    try:
        errors = response.json().get("error", {}).get("errors", [])
    except ValueError:
        return set()
    return {str(item.get("reason", "")) for item in errors}


def _raise_for(response: httpx2.Response) -> None:
    if response.status_code < 400:
        return
    if response.status_code == 401:
        raise RevokedAuthorizationError(REVOKED_MESSAGE)
    if response.status_code in {403, 429} and _reasons(response) & QUOTA_REASONS:
        raise QuotaExhaustedError(QUOTA_MESSAGE)
    if response.status_code == 429 or response.status_code >= 500:
        raise CatalogTransientError(TRANSIENT_MESSAGE)
    if response.status_code == 400 and "invalid_grant" in response.text:
        raise RevokedAuthorizationError(REVOKED_MESSAGE)
    raise CatalogPermanentError(f"{REJECTED_MESSAGE} (HTTP {response.status_code})")


# OAuth


def authorization_url(*, client_id: str, redirect_uri: str, state: str) -> str:
    """`access_type=offline` e `prompt=consent` garantem o token de renovação."""
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
        }
    )
    return f"{AUTH_URL}?{query}"


@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str | None
    scopes: tuple[str, ...]


@dataclass(frozen=True)
class ChannelInfo:
    channel_id: str
    title: str


class YouTubePublisher:
    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        transport: httpx2.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._http = httpx2.Client(timeout=TIMEOUT, transport=transport)
        self._sleep = sleep

    def close(self) -> None:
        self._http.close()

    def _send(self, method: str, url: str, **kwargs: Any) -> httpx2.Response:
        try:
            return self._http.request(method, url, **kwargs)
        except httpx2.TransportError as exc:
            raise CatalogTransientError(TRANSIENT_MESSAGE) from exc

    def exchange_code(self, code: str, *, redirect_uri: str) -> Tokens:
        response = self._send(
            "POST",
            TOKEN_URL,
            data={
                "code": code,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        _raise_for(response)
        body = response.json()
        return Tokens(
            access_token=str(body["access_token"]),
            refresh_token=body.get("refresh_token"),
            scopes=tuple(str(body.get("scope", "")).split()),
        )

    def access_token(self, refresh_token: str) -> str:
        response = self._send(
            "POST",
            TOKEN_URL,
            data={
                "refresh_token": refresh_token,
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "grant_type": "refresh_token",
            },
        )
        _raise_for(response)
        return str(response.json()["access_token"])

    def my_channel(self, access_token: str) -> ChannelInfo:
        response = self._send(
            "GET",
            f"{API_URL}/channels",
            params={"part": "snippet", "mine": "true"},
            headers={"Authorization": f"Bearer {access_token}"},
        )
        _raise_for(response)
        items = response.json().get("items") or []
        if not items:
            raise CatalogPermanentError("A conta autorizada não tem canal no YouTube.")
        return ChannelInfo(channel_id=str(items[0]["id"]), title=str(items[0]["snippet"]["title"]))

    # Envio do vídeo

    def start_upload(self, access_token: str, metadata: dict[str, Any], size: int) -> str:
        """Abre a sessão do envio retomável e devolve a URI dela, que deve ser guardada."""
        response = self._send(
            "POST",
            f"{UPLOAD_URL}/videos",
            params={"uploadType": "resumable", "part": "snippet,status"},
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(size),
                "X-Upload-Content-Type": "video/mp4",
            },
            content=json.dumps(metadata).encode(),
        )
        _raise_for(response)
        location = response.headers.get("location")
        if not location:
            raise CatalogTransientError(TRANSIENT_MESSAGE)
        return location

    def _uploaded_bytes(
        self, access_token: str, session_uri: str, size: int
    ) -> int | dict[str, Any]:
        """Quanto o YouTube já recebeu; se o envio já terminou, devolve o vídeo criado."""
        response = self._send(
            "PUT",
            session_uri,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Length": "0",
                "Content-Range": f"bytes */{size}",
            },
        )
        if response.status_code in {200, 201}:
            body: dict[str, Any] = response.json()
            return body
        if response.status_code == 404:
            raise UploadSessionExpiredError(EXPIRED_SESSION_MESSAGE)
        if response.status_code != 308:
            _raise_for(response)
        received = response.headers.get("range")
        return int(received.rsplit("-", 1)[1]) + 1 if received else 0

    def upload(
        self,
        access_token: str,
        session_uri: str,
        path: Path,
        *,
        on_progress: Callable[[float], None] | None = None,
    ) -> dict[str, Any]:
        """Envia a partir de onde o YouTube parou e devolve o recurso do vídeo criado."""
        size = path.stat().st_size
        state = self._uploaded_bytes(access_token, session_uri, size)
        if isinstance(state, dict):
            return state
        offset = state
        with path.open("rb") as handle:
            while offset < size:
                handle.seek(offset)
                chunk = handle.read(CHUNK_BYTES)
                last = offset + len(chunk) - 1
                response = self._send(
                    "PUT",
                    session_uri,
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Length": str(len(chunk)),
                        "Content-Type": "video/mp4",
                        "Content-Range": f"bytes {offset}-{last}/{size}",
                    },
                    content=chunk,
                )
                if response.status_code in {200, 201}:
                    if on_progress:
                        on_progress(1.0)
                    body: dict[str, Any] = response.json()
                    return body
                if response.status_code == 404:
                    raise UploadSessionExpiredError(EXPIRED_SESSION_MESSAGE)
                if response.status_code != 308:
                    _raise_for(response)
                received = response.headers.get("range")
                offset = int(received.rsplit("-", 1)[1]) + 1 if received else 0
                if on_progress:
                    on_progress(offset / size)
        raise CatalogTransientError(TRANSIENT_MESSAGE)

    def set_thumbnail(self, access_token: str, video_id: str, path: Path) -> None:
        response = self._send(
            "POST",
            f"{UPLOAD_URL}/thumbnails/set",
            params={"videoId": video_id, "uploadType": "media"},
            headers={"Authorization": f"Bearer {access_token}", "Content-Type": "image/jpeg"},
            content=path.read_bytes(),
        )
        _raise_for(response)

    def insert_caption(
        self, access_token: str, video_id: str, path: Path, *, language: str, name: str
    ) -> None:
        boundary = "clipforge-legenda"
        metadata = json.dumps(
            {"snippet": {"videoId": video_id, "language": language, "name": name[:150]}}
        )
        crlf = "\r\n"
        head = (
            f"--{boundary}{crlf}Content-Type: application/json; charset=UTF-8{crlf}{crlf}"
            f"{metadata}{crlf}"
            f"--{boundary}{crlf}Content-Type: application/octet-stream{crlf}{crlf}"
        )
        body = head.encode() + path.read_bytes() + f"{crlf}--{boundary}--{crlf}".encode()
        response = self._send(
            "POST",
            f"{UPLOAD_URL}/captions",
            params={"uploadType": "multipart", "part": "snippet"},
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": f"multipart/related; boundary={boundary}",
            },
            content=body,
        )
        _raise_for(response)
