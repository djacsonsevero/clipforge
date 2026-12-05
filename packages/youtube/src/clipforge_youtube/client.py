"""Metadados pela YouTube Data API. Não baixa vídeos (docs/adr/0004-aquisicao-de-arquivos.md).

Usa `playlistItems.list` e `videos.list`, de 1 unidade cada, e nunca `search.list`, cujo limite
é de apenas 100 chamadas por dia. A chave vai em um cabeçalho, para não aparecer em URLs nos logs.
O custo de `videos.list` não depende das partes pedidas, então `statistics` sai de graça.
"""

import re
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import httpx2

from clipforge_core.domain.catalog import (
    CatalogError,
    CatalogPermanentError,
    CatalogTransientError,
    QuotaExhaustedError,
    QuotaGuard,
    VideoFacts,
)
from clipforge_core.domain.enums import PlatformLicense
from clipforge_core.services.quota import EXHAUSTED_MESSAGE
from clipforge_youtube.urls import SourceTarget, TargetKind, parse_source_url

BASE_URL = "https://www.googleapis.com/youtube/v3/"
PAGE_SIZE = 50
UNITS_PER_CALL = 1
TIMEOUT_SECONDS = 15

DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")
PLATFORM_LICENSES = {
    "youtube": PlatformLicense.STANDARD,
    "creativeCommon": PlatformLicense.CREATIVE_COMMONS,
}

QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded"}
RATE_REASONS = {"rateLimitExceeded", "userRateLimitExceeded"}
# Só textos desta tabela chegam ao painel: a resposta do Google nunca é repassada.
PERMANENT_MESSAGES = {
    "keyInvalid": "O YouTube recusou a chave da API.",
    "keyExpired": "A chave da API do YouTube expirou.",
    "accessNotConfigured": "A YouTube Data API não está ativada neste projeto do Google Cloud.",
    "ipRefererBlocked": "As restrições da chave da API bloquearam esta chamada.",
    "forbidden": "O YouTube negou o acesso a este recurso.",
}
DEFAULT_PERMANENT_MESSAGE = "O YouTube recusou a consulta."


def parse_duration(value: str | None) -> int | None:
    """Converte a duração ISO 8601 do YouTube, como PT1H2M3S, em segundos."""
    match = DURATION.fullmatch(value or "")
    if match is None:
        return None
    days, hours, minutes, seconds = (int(item or 0) for item in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _error_reason(response: httpx2.Response) -> str | None:
    try:
        errors = response.json()["error"]["errors"]
        return str(errors[0]["reason"])
    except (ValueError, KeyError, IndexError, TypeError):
        return None


def _parse_datetime(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _parse_count(value: Any) -> int | None:
    """A API devolve contagens como texto, e omite as que o canal esconde."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_facts(item: dict[str, Any]) -> VideoFacts:
    snippet = item.get("snippet", {})
    details = item.get("contentDetails", {})
    video_id = str(item["id"])
    return VideoFacts(
        video_id=video_id,
        url=f"https://www.youtube.com/watch?v={video_id}",
        title=snippet.get("title", ""),
        description=snippet.get("description", ""),
        tags=tuple(snippet.get("tags", ())),
        channel_id=snippet.get("channelId"),
        channel_title=snippet.get("channelTitle"),
        published_at=_parse_datetime(snippet.get("publishedAt")),
        duration_seconds=parse_duration(details.get("duration")),
        # Um valor desconhecido fica sem licença, e o portão nega.
        platform_license=PLATFORM_LICENSES.get(item.get("status", {}).get("license", "")),
        licensed_content=bool(details.get("licensedContent", False)),
        is_live=snippet.get("liveBroadcastContent", "none") != "none",
        view_count=_parse_count(item.get("statistics", {}).get("viewCount")),
    )


class YouTubeClient:
    def __init__(
        self, api_key: str, quota: QuotaGuard, *, transport: httpx2.BaseTransport | None = None
    ) -> None:
        self._quota = quota
        self._http = httpx2.Client(
            base_url=BASE_URL,
            headers={"X-Goog-Api-Key": api_key},
            timeout=TIMEOUT_SECONDS,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    def _get(
        self, path: str, params: dict[str, str | int], *, empty_on_404: bool = False
    ) -> dict[str, Any]:
        self._quota.reserve(UNITS_PER_CALL)
        try:
            response = self._http.get(path, params=params)
        except httpx2.TransportError as exc:
            raise CatalogTransientError("Falha de rede ao consultar o YouTube.") from exc
        if response.is_success:
            payload: dict[str, Any] = response.json()
            return payload
        if empty_on_404 and response.status_code == 404:
            return {}
        raise self._error_for(response)

    def _error_for(self, response: httpx2.Response) -> CatalogError:
        reason = _error_reason(response)
        if reason in QUOTA_REASONS:
            self._quota.mark_exhausted()
            return QuotaExhaustedError(EXHAUSTED_MESSAGE)
        if reason in RATE_REASONS or response.status_code == 429 or response.is_server_error:
            return CatalogTransientError(f"YouTube indisponível (HTTP {response.status_code}).")
        return CatalogPermanentError(
            PERMANENT_MESSAGES.get(reason or "", DEFAULT_PERMANENT_MESSAGE)
        )

    def _uploads_playlist(self, target: SourceTarget) -> str:
        filter_name = {
            TargetKind.HANDLE: "forHandle",
            TargetKind.CHANNEL_ID: "id",
            TargetKind.USERNAME: "forUsername",
        }[target.kind]
        payload = self._get("channels", {"part": "contentDetails", filter_name: target.value})
        items = payload.get("items") or []
        if not items:
            raise CatalogPermanentError("Canal não encontrado no YouTube.")
        return str(items[0]["contentDetails"]["relatedPlaylists"]["uploads"])

    def iter_video_id_pages(self, source_url: str) -> Iterator[list[str]]:
        target = parse_source_url(source_url)
        if target.kind is TargetKind.VIDEO:
            yield [target.value]
            return

        playlist = self._uploads_playlist(target)
        page_token = ""
        while True:
            params: dict[str, str | int] = {
                "part": "contentDetails",
                "playlistId": playlist,
                "maxResults": PAGE_SIZE,
            }
            if page_token:
                params["pageToken"] = page_token
            # Um canal sem nenhum envio responde 404 na playlist de uploads.
            payload = self._get("playlistItems", params, empty_on_404=not page_token)
            video_ids = [item["contentDetails"]["videoId"] for item in payload.get("items", [])]
            if video_ids:
                yield video_ids
            page_token = payload.get("nextPageToken", "")
            if not page_token:
                return

    def get_videos(self, video_ids: list[str]) -> list[VideoFacts]:
        facts: list[VideoFacts] = []
        for start in range(0, len(video_ids), PAGE_SIZE):
            chunk = video_ids[start : start + PAGE_SIZE]
            payload = self._get(
                "videos",
                {"part": "snippet,contentDetails,status,statistics", "id": ",".join(chunk)},
            )
            facts.extend(_to_facts(item) for item in payload.get("items", []))
        return facts
