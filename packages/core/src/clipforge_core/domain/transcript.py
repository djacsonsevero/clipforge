from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class TranscriptWord:
    start_ms: int
    end_ms: int
    text: str
    confidence: float


@dataclass(frozen=True)
class TranscriptSegmentData:
    start_ms: int
    end_ms: int
    text: str
    confidence: float
    words: tuple[TranscriptWord, ...]


@dataclass(frozen=True)
class TranscriptResult:
    language: str
    segments: tuple[TranscriptSegmentData, ...]


class TranscriptionEngine(Protocol):
    name: str
    model: str

    def transcribe(
        self,
        audio: Path,
        *,
        language: str | None,
        on_progress: Callable[[float], None] | None = None,
        glossary: Sequence[str] = (),
    ) -> TranscriptResult: ...


def average_confidence(segments: tuple[TranscriptSegmentData, ...]) -> float | None:
    """Ponderada pela duração: um trecho longo pesa mais que uma interjeição."""
    total = sum(item.end_ms - item.start_ms for item in segments)
    if not total:
        return None
    weighted = sum(item.confidence * (item.end_ms - item.start_ms) for item in segments)
    return round(weighted / total, 4)
