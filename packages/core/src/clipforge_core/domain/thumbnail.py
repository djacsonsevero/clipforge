"""Texto da capa do corte: poucas palavras, uma em destaque (docs/adr/0013)."""

import re
from dataclasses import dataclass

from clipforge_core.domain.editing import clean_overlay_text, wrap_text

MIN_WORDS = 2
MAX_WORDS = 6
FALLBACK_WORDS = 5
# Largura de linha na capa 1280x720, com o texto ocupando a metade esquerda em letra grande.
LINE_CHARS = 14
MAX_LINES = 4
EDGE_PUNCTUATION = re.compile(r"^[\W_]+|[\W_]+$")


@dataclass(frozen=True)
class ThumbnailLine:
    text: str
    highlight: bool


def _bare(word: str) -> str:
    return EDGE_PUNCTUATION.sub("", word).casefold()


def thumbnail_words(
    text: str, keyword: str, *, fallback_title: str
) -> tuple[list[str], str | None]:
    """As palavras da capa e a palavra de destaque, se ela estiver entre elas.

    Sugestão vazia, curta ou longa demais cai para as primeiras palavras do título.
    """
    words = clean_overlay_text(text, max_length=80).split()
    if not MIN_WORDS <= len(words) <= MAX_WORDS:
        words = clean_overlay_text(fallback_title, max_length=200).split()[:FALLBACK_WORDS]
        words = [word.rstrip(":;,") for word in words]
    target = _bare(keyword)
    match = next((word for word in words if target and _bare(word) == target), None)
    return words, match


def thumbnail_lines(words: list[str], keyword: str | None) -> list[ThumbnailLine]:
    """A palavra de destaque fica numa linha só dela, na cor de destaque; o resto em volta."""
    if keyword is None or keyword not in words:
        return [
            ThumbnailLine(line.upper(), False)
            for line in wrap_text(" ".join(words), width=LINE_CHARS, max_lines=MAX_LINES)
        ]
    index = words.index(keyword)
    before, after = words[:index], words[index + 1 :]
    lines: list[ThumbnailLine] = []
    if before:
        lines += [
            ThumbnailLine(line.upper(), False)
            for line in wrap_text(" ".join(before), width=LINE_CHARS, max_lines=2)
        ]
    lines.append(ThumbnailLine(keyword.upper(), True))
    if after:
        lines += [
            ThumbnailLine(line.upper(), False)
            for line in wrap_text(" ".join(after), width=LINE_CHARS, max_lines=2)
        ]
    return lines[:MAX_LINES]
