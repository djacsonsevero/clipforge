"""FFprobe e FFmpeg sobre arquivos recebidos, tratados sempre como não confiáveis."""

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from clipforge_core.domain.catalog import MediaFileError

# Só formatos de arquivo único. Isso recusa playlists (HLS, concat), que podem ler outros arquivos
# do disco ou da rede mesmo com a extensão de um vídeo comum.
INPUT_RESTRICTIONS = [
    "-format_whitelist",
    "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mp3,wav,flac,ogg,aac",
    "-protocol_whitelist",
    "file",
]
PROBE_TIMEOUT_SECONDS = 120
SAMPLE_RATE = 16000
INVALID_FILE_MESSAGE = "O arquivo está corrompido ou não é um vídeo ou áudio suportado."


@dataclass(frozen=True)
class MediaInfo:
    codec: str | None
    width: int | None
    height: int | None
    duration_seconds: int | None
    has_audio: bool


def probe(path: Path) -> MediaInfo:
    try:
        completed = subprocess.run(  # noqa: S603
            [  # noqa: S607
                "ffprobe",
                "-v",
                "error",
                *INPUT_RESTRICTIONS,
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(path),
            ],
            capture_output=True,
            check=True,
            timeout=PROBE_TIMEOUT_SECONDS,
        )
        payload = json.loads(completed.stdout)
    except (subprocess.SubprocessError, ValueError) as exc:
        raise MediaFileError(INVALID_FILE_MESSAGE) from exc

    streams = payload.get("streams", [])
    video = next((item for item in streams if item.get("codec_type") == "video"), None)
    audio = next((item for item in streams if item.get("codec_type") == "audio"), None)
    if video is None and audio is None:
        raise MediaFileError(INVALID_FILE_MESSAGE)
    main = video or audio or {}
    duration = payload.get("format", {}).get("duration")
    return MediaInfo(
        codec=main.get("codec_name"),
        width=video.get("width") if video else None,
        height=video.get("height") if video else None,
        duration_seconds=round(float(duration)) if duration else None,
        has_audio=audio is not None,
    )


def extract_audio(source: Path, target: Path, *, timeout_seconds: int) -> None:
    """WAV mono em 16 kHz, o formato que o Whisper usa internamente."""
    try:
        subprocess.run(  # noqa: S603
            [  # noqa: S607
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                *INPUT_RESTRICTIONS,
                "-i",
                str(source),
                "-vn",
                "-ac",
                "1",
                "-ar",
                str(SAMPLE_RATE),
                "-c:a",
                "pcm_s16le",
                "-f",
                "wav",
                "-y",
                str(target),
            ],
            capture_output=True,
            check=True,
            timeout=timeout_seconds,
        )
    except subprocess.SubprocessError as exc:
        target.unlink(missing_ok=True)
        raise MediaFileError("Não foi possível extrair o áudio do arquivo.") from exc
