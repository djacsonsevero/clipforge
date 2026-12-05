"""Motor de transcrição, atrás de uma interface para poder ser trocado."""

import math
import wave
from collections.abc import Callable, Sequence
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


HOTWORDS_MAX_CHARS = 400


def hotwords(glossary: Sequence[str]) -> str | None:
    """Termos do glossário numa dica curta: dica longa demais confunde o modelo."""
    text = ""
    for term in glossary:
        clean = " ".join(term.split())
        if not clean:
            continue
        candidate = f"{text}, {clean}" if text else clean
        if len(candidate) > HOTWORDS_MAX_CHARS:
            break
        text = candidate
    return text or None


class FasterWhisperEngine:
    def __init__(self, *, model: str, device: str, compute_type: str) -> None:
        self.name = ENGINE_NAME
        self.model = model
        self._device = device
        self._compute_type = compute_type

    def transcribe(
        self,
        audio: Path,
        *,
        language: str | None,
        on_progress: Callable[[float], None] | None = None,
        glossary: Sequence[str] = (),
    ) -> TranscriptResult:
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
            # Nomes e termos do perfil do canal, como dica de vocabulário (docs/adr/0011).
            hotwords=hotwords(glossary),
        )
        # Os segmentos saem aos poucos: o fim de cada um, sobre a duração do áudio, é o avanço.
        total = float(getattr(info, "duration", 0) or 0)
        segments: list[TranscriptSegmentData] = []
        for raw in raw_segments:
            converted = convert_segment(raw)
            if converted is not None:
                segments.append(converted)
            if on_progress is not None and total > 0:
                on_progress(min(float(raw.end) / total, 1.0))
        return TranscriptResult(language=info.language, segments=tuple(segments))
