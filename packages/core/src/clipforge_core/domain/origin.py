"""Origem do material: só episódios e vídeos completos dos canais originais (docs/adr/0010).

Cortes de canais de cortes não entram: além de ser cópia de cópia, o conteúdo já foi
reivindicado ou cortado por outra pessoa, e o risco de conteúdo reutilizado só aumenta.
"""

import re
import unicodedata
from enum import StrEnum

# Nome de canal que se apresenta como canal de cortes. "Corte", no singular, fica de fora:
# aparece em nomes e títulos comuns ("O corte de gastos").
CUT_CHANNEL_WORDS = re.compile(r"\b(cortes|clipes|clips|highlights|melhores momentos)\b")
# Handles não têm espaço: "cortesdoflow", "flowcortes", "podcastclips".
CUT_HANDLE = re.compile(r"cortes|clipes$|clips$|^clipes|^clips|highlights")
# Título de vídeo que é, ele mesmo, um corte: marcações explícitas, não a palavra solta.
CUT_TITLE = re.compile(
    r"#shorts?\b|#cortes?\b|[(\[]\s*cortes?\s*[)\]]|\bcortes (do|da|de|dos|das)\b"
    r"|\bmelhores momentos\b|^cortes?\s*[|:\-\u2013\u2014]"
    r"|[|\-\u2013\u2014]\s*cortes?\s*($|[|\-\u2013\u2014#(\[])"
)


class OriginReason(StrEnum):
    CUT_CHANNEL = "CUT_CHANNEL"
    CUT_VIDEO = "CUT_VIDEO"
    NOT_FULL_EPISODE = "NOT_FULL_EPISODE"


def _plain(text: str) -> str:
    """Sem acentos e em minúsculas, para "Melhores Momentos" e "melhores momentos" casarem."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def looks_like_cut_channel(*names: str | None) -> bool:
    for name in names:
        if not name:
            continue
        plain = _plain(name)
        if CUT_CHANNEL_WORDS.search(plain):
            return True
        for part in re.split(r"[/@?=&.]+", plain):
            if part and " " not in part and CUT_HANDLE.search(part):
                return True
    return False


def looks_like_cut_video(title: str | None) -> bool:
    return bool(title) and bool(CUT_TITLE.search(_plain(title or "")))


def check_origin(
    *,
    title: str | None,
    channel_title: str | None,
    duration_seconds: int | None,
    min_duration_seconds: int,
) -> OriginReason | None:
    """Motivo da recusa, ou None se o vídeo parece um episódio completo do canal original.

    Duração desconhecida não recusa: ela é conferida de novo quando o arquivo chega.
    """
    if looks_like_cut_channel(channel_title):
        return OriginReason.CUT_CHANNEL
    if looks_like_cut_video(title):
        return OriginReason.CUT_VIDEO
    if duration_seconds is not None and duration_seconds < min_duration_seconds:
        return OriginReason.NOT_FULL_EPISODE
    return None
