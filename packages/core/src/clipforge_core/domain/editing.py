"""Plano de edição de um corte: o que entra, o que sai e onde caem os capítulos (docs/adr/0011).

Regras puras, sem FFmpeg: o pacote de vídeo só executa o plano.
"""

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from clipforge_core.domain.clips import Word

# Pausas mais longas que isto viram uma pausa curta: em podcast, o silêncio longo derruba a
# retenção, e cortá-lo não muda o que foi dito.
MAX_PAUSE_MS = 2_000
KEPT_PAUSE_MS = 600
# Abertura e encerramento do vídeo final (docs/adr/0011).
INTRO_MS = 7_000
OUTRO_MS = 5_000


@dataclass(frozen=True)
class Segment:
    """Trecho mantido, no tempo do arquivo original."""

    start_ms: int
    end_ms: int

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


def plan_segments(
    words: Sequence[Word],
    start_ms: int,
    end_ms: int,
    *,
    max_pause_ms: int = MAX_PAUSE_MS,
    kept_pause_ms: int = KEPT_PAUSE_MS,
) -> list[Segment]:
    """Divide o corte nos silêncios longos entre palavras, deixando uma pausa curta no lugar."""
    inside = [word for word in words if word.start_ms >= start_ms and word.end_ms <= end_ms]
    if len(inside) < 2:
        return [Segment(start_ms, end_ms)]
    half = kept_pause_ms // 2
    segments: list[Segment] = []
    current = start_ms
    for previous, following in pairwise(inside):
        if following.start_ms - previous.end_ms > max_pause_ms:
            segments.append(Segment(current, previous.end_ms + half))
            current = following.start_ms - half
    segments.append(Segment(current, end_ms))
    return [segment for segment in segments if segment.duration_ms > 0]


def output_duration_ms(segments: Sequence[Segment]) -> int:
    return sum(segment.duration_ms for segment in segments)


def map_time(segments: Sequence[Segment], source_ms: int) -> int:
    """Instante do arquivo original no vídeo editado; dentro de um silêncio cortado, o fim dele."""
    elapsed = 0
    for segment in segments:
        if source_ms < segment.start_ms:
            return elapsed
        if source_ms <= segment.end_ms:
            return elapsed + source_ms - segment.start_ms
        elapsed += segment.duration_ms
    return elapsed


def remap_chapters(
    chapters: Sequence[Mapping[str, Any]],
    clip_start_ms: int,
    segments: Sequence[Segment],
    *,
    intro_ms: int = 0,
) -> list[dict[str, Any]]:
    """Capítulos no tempo do vídeo final.

    O primeiro fica em 0:00 e cobre também a abertura: um capítulo só da abertura teria menos dos
    10 s que o YouTube exige. Os demais andam a duração da abertura.
    """
    remapped: list[dict[str, Any]] = []
    for index, chapter in enumerate(chapters):
        offset = int(chapter.get("start_ms", 0))
        start = 0 if index == 0 else intro_ms + map_time(segments, clip_start_ms + offset)
        remapped.append({**chapter, "start_ms": start})
    return remapped


def youtube_chapters(chapters: Sequence[Mapping[str, Any]]) -> str:
    """Capítulos no formato da descrição do YouTube: "0:00 Título", um por linha."""
    lines = []
    for chapter in chapters:
        seconds = int(chapter.get("start_ms", 0)) // 1000
        hours, rest = divmod(seconds, 3600)
        clock = (
            f"{hours}:{rest // 60:02d}:{rest % 60:02d}"
            if hours
            else f"{rest // 60}:{rest % 60:02d}"
        )
        lines.append(f"{clock} {clean_overlay_text(str(chapter.get('title', '')))}")
    return "\n".join(lines)


def clean_overlay_text(text: str, *, max_length: int = 400) -> str:
    """Texto que vai para a tela: sem caracteres de controle, espaços simples, tamanho limitado."""
    # Quebras de linha e tabulações viram espaço; os demais caracteres de controle somem.
    printable = "".join(
        (" " if char.isspace() else "") if unicodedata.category(char)[0] == "C" else char
        for char in text
    )
    collapsed = " ".join(printable.split())
    if len(collapsed) <= max_length:
        return collapsed
    return collapsed[: max_length - 1].rstrip() + "…"


def wrap_text(text: str, *, width: int, max_lines: int) -> list[str]:
    """Quebra por palavras; o que não couber nas linhas termina em reticências."""
    lines: list[str] = []
    current = ""
    for word in clean_overlay_text(text).split():
        candidate = f"{current} {word}".strip()
        if len(candidate) <= width or not current:
            current = candidate
            continue
        lines.append(current)
        current = word
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        kept = lines[:max_lines]
        kept[-1] = kept[-1][: max(width - 1, 1)].rstrip() + "…"
        return kept
    return lines
