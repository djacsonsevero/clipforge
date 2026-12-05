"""Legendas do corte a partir das palavras transcritas, no tempo do vídeo final (docs/adr/0012).

Regras de legibilidade usuais em legendagem: até 2 linhas de 42 caracteres, de 1 a 7 segundos por
legenda, quebra preferida em fim de frase ou em pausa, e linhas equilibradas.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from clipforge_core.domain.clips import Word
from clipforge_core.domain.editing import Segment, map_time

MAX_LINE_CHARS = 42
MAX_LINES = 2
MAX_CUE_MS = 7_000
MIN_CUE_MS = 1_000
# Pausa que encerra a legenda mesmo sem pontuação.
BREAK_PAUSE_MS = 700
SENTENCE_END = re.compile(r"[.!?…][\"'”»)\]]*$")


@dataclass(frozen=True)
class Cue:
    start_ms: int
    end_ms: int
    lines: tuple[str, ...]


def _balanced_lines(words: Sequence[str]) -> tuple[str, ...]:
    """Uma linha se couber; senão, duas, com a quebra que deixa as linhas mais parecidas."""
    text = " ".join(words)
    if len(text) <= MAX_LINE_CHARS:
        return (text,)
    best: tuple[str, str] | None = None
    for index in range(1, len(words)):
        first, second = " ".join(words[:index]), " ".join(words[index:])
        if len(first) > MAX_LINE_CHARS or len(second) > MAX_LINE_CHARS:
            continue
        if best is None or abs(len(first) - len(second)) < abs(len(best[0]) - len(best[1])):
            best = (first, second)
    if best is None:
        # Palavra única muito longa: não há como quebrar sem cortar a palavra.
        return (text,)
    return best


def _fits(words: Sequence[str]) -> bool:
    text = " ".join(words)
    if len(text) <= MAX_LINE_CHARS:
        return True
    return len(text) <= MAX_LINE_CHARS * MAX_LINES and len(_balanced_lines(words)) == MAX_LINES


def caption_cues(
    words: Sequence[Word], segments: Sequence[Segment], *, offset_ms: int = 0
) -> list[Cue]:
    """Agrupa as palavras do corte em legendas, já no tempo do vídeo editado."""
    if not segments:
        return []
    start, end = segments[0].start_ms, segments[-1].end_ms
    inside = [
        word
        for word in words
        if word.start_ms >= start
        and word.end_ms <= end
        and word.text.strip()
        and any(seg.start_ms <= word.start_ms <= seg.end_ms for seg in segments)
    ]
    cues: list[Cue] = []
    group: list[Word] = []

    def flush() -> None:
        if not group:
            return
        cue_start = offset_ms + map_time(segments, group[0].start_ms)
        cue_end = offset_ms + map_time(segments, group[-1].end_ms)
        cue_end = max(cue_end, cue_start + MIN_CUE_MS)
        lines = _balanced_lines([" ".join(item.text.split()) for item in group])
        cues.append(Cue(cue_start, cue_end, lines))
        group.clear()

    for index, word in enumerate(inside):
        texts = [" ".join(item.text.split()) for item in [*group, word]]
        too_long = group and (not _fits(texts) or word.end_ms - group[0].start_ms > MAX_CUE_MS)
        if too_long:
            flush()
        group.append(word)
        following = inside[index + 1] if index + 1 < len(inside) else None
        pause = following.start_ms - word.end_ms if following else 0
        if SENTENCE_END.search(word.text.strip()) or pause >= BREAK_PAUSE_MS:
            flush()
    flush()
    # Uma legenda nunca invade a seguinte.
    adjusted: list[Cue] = []
    for current, following_cue in zip(cues, [*cues[1:], None], strict=True):
        end_ms = current.end_ms
        if following_cue is not None:
            end_ms = min(end_ms, following_cue.start_ms)
        adjusted.append(Cue(current.start_ms, max(end_ms, current.start_ms + 1), current.lines))
    return adjusted


def _clock(ms: int, separator: str) -> str:
    hours, rest = divmod(ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{millis:03d}"


def to_srt(cues: Sequence[Cue]) -> str:
    blocks = [
        f"{index}\n{_clock(cue.start_ms, ',')} --> {_clock(cue.end_ms, ',')}\n"
        + "\n".join(cue.lines)
        for index, cue in enumerate(cues, start=1)
    ]
    return "\n\n".join(blocks) + "\n" if blocks else ""


def to_vtt(cues: Sequence[Cue]) -> str:
    blocks = [
        f"{_clock(cue.start_ms, '.')} --> {_clock(cue.end_ms, '.')}\n" + "\n".join(cue.lines)
        for cue in cues
    ]
    return "WEBVTT\n\n" + "\n\n".join(blocks) + ("\n" if blocks else "")
