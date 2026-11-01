"""Motor de transcrição, atrás de uma interface para poder ser trocado."""

import math
import wave
from pathlib import Path
from typing import Any

import numpy as np

from clipforge_core.domain.transcript import TranscriptResult, TranscriptSegmentData, TranscriptWord

ENGINE_NAME = "faster_whisper"


def _millis(seconds: float) -> int:
    return round(seconds * 1000)


def load_wav_samples(path: Path) -> Any:
    """Lê o WAV de extract_audio. Entregar as amostras evita decodificar tudo de novo no motor."""
    with wave.open(str(path), "rb") as handle:
        frames = handle.readframes(handle.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def _segment_confidence(raw: Any, words: tuple[TranscriptWord, ...]) -> float:
    """O avg_logprob vale para uma janela de 30 s inteira; as palavras distinguem cada trecho."""
    if words:
        return round(sum(word.confidence for word in words) / len(words), 4)
    return round(min(math.exp(raw.avg_logprob), 1.0), 4)


def convert_segment(raw: Any) -> TranscriptSegmentData | None:
    """Ignora trechos vazios. O texto e os tempos vêm do motor, sem nenhuma alteração editorial."""
    text = raw.text.strip()
    if not text:
        return None
    start_ms = _millis(raw.start)
    words = tuple(
        TranscriptWord(
            start_ms=_millis(word.start),
            end_ms=max(_millis(word.end), _millis(word.start) + 1),
            text=word.word.strip(),
            confidence=round(float(word.probability), 4),
        )
        for word in (raw.words or ())
        if word.word.strip()
    )
    return TranscriptSegmentData(
        start_ms=start_ms,
        end_ms=max(_millis(raw.end), start_ms + 1),
        text=text,
        confidence=_segment_confidence(raw, words),
        words=words,
    )


class FasterWhisperEngine:
    def __init__(self, *, model: str, device: str, compute_type: str) -> None:
        self.name = ENGINE_NAME
        self.model = model
        self._device = device
        self._compute_type = compute_type

    def transcribe(self, audio: Path, *, language: str | None) -> TranscriptResult:
        """Carrega o modelo a cada job: a memória, de alguns GB, volta ao sistema ao terminar."""
        from faster_whisper import WhisperModel

        model = WhisperModel(self.model, device=self._device, compute_type=self._compute_type)
        raw_segments, info = model.transcribe(
            load_wav_samples(audio),
            language=language,
            word_timestamps=True,
            vad_filter=True,
            # Reduz a repetição em laço, um defeito conhecido do Whisper em trechos sem fala.
            condition_on_previous_text=False,
        )
        converted = (convert_segment(item) for item in raw_segments)
        return TranscriptResult(
            language=info.language,
            segments=tuple(item for item in converted if item is not None),
        )
