"""Identifica para o que aponta a URL de uma fonte do YouTube."""

import re
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import parse_qs, unquote, urlsplit

from clipforge_core.domain.catalog import CatalogPermanentError

CHANNEL_ID = re.compile(r"^UC[\w-]{22}$")
VIDEO_ID = re.compile(r"^[\w-]{11}$")
HANDLE = re.compile(r"^@[\w.-]{1,60}$")
USERNAME = re.compile(r"^[\w.-]{1,60}$")
HOSTS = ("youtube.com", "youtu.be")

UNSUPPORTED_MESSAGE = (
    "URL não suportada. Use o canal (youtube.com/@nome ou youtube.com/channel/UC...) "
    "ou um vídeo (youtube.com/watch?v=...)."
)


class TargetKind(StrEnum):
    HANDLE = "handle"
    CHANNEL_ID = "channel_id"
    USERNAME = "username"
    VIDEO = "video"


@dataclass(frozen=True)
class SourceTarget:
    kind: TargetKind
    value: str


def parse_source_url(url: str) -> SourceTarget:
    """Playlists ficam de fora: podem misturar vídeos de terceiros sob a mesma autorização."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if not any(host == known or host.endswith(f".{known}") for known in HOSTS):
        raise CatalogPermanentError(UNSUPPORTED_MESSAGE)
    segments = [unquote(item) for item in parts.path.split("/") if item]
    target = _from_segments(host, segments, parts.query)
    if target is None:
        raise CatalogPermanentError(UNSUPPORTED_MESSAGE)
    return target


def _from_segments(host: str, segments: list[str], query: str) -> SourceTarget | None:
    if not segments:
        return None
    first = segments[0]
    if host == "youtu.be" or host.endswith(".youtu.be"):
        return _video(first)
    if first == "watch":
        return _video(parse_qs(query).get("v", [""])[0])
    if first in {"shorts", "live", "embed"} and len(segments) > 1:
        return _video(segments[1])
    if HANDLE.fullmatch(first):
        return SourceTarget(TargetKind.HANDLE, first)
    if first == "channel" and len(segments) > 1 and CHANNEL_ID.fullmatch(segments[1]):
        return SourceTarget(TargetKind.CHANNEL_ID, segments[1])
    if first == "user" and len(segments) > 1 and USERNAME.fullmatch(segments[1]):
        return SourceTarget(TargetKind.USERNAME, segments[1])
    return None


def _video(value: str) -> SourceTarget | None:
    return SourceTarget(TargetKind.VIDEO, value) if VIDEO_ID.fullmatch(value) else None
