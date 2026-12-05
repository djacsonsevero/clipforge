"""Capa do corte em 1280x720, com a identidade do canal (docs/adr/0013).

Com fonte de vídeo, um quadro do trecho ocupa a direita; só com áudio, o símbolo da marca. O
texto fica à esquerda, em letra grande, com a palavra de destaque na cor da marca.
"""

import json
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from clipforge_core.domain.thumbnail import ThumbnailLine
from clipforge_video.render import INPUT_RESTRICTIONS, Brand, RenderError, _font, _Texts

WIDTH = 1280
HEIGHT = 720
# Limite do YouTube para capas personalizadas.
MAX_BYTES = 2 * 1024 * 1024
TITLE_SIZE = 92
LINE_HEIGHT = 108


@dataclass(frozen=True)
class ThumbnailSpec:
    source: Path
    has_video: bool
    frame_at_seconds: float
    lines: Sequence[ThumbnailLine]
    program: str
    brand: Brand


def _text_blocks(texts: _Texts, spec: ThumbnailSpec) -> list[str]:
    title_font, body_font = _font("title"), _font("body")
    brand = spec.brand
    top = (HEIGHT - len(spec.lines) * LINE_HEIGHT) // 2 - 20
    blocks = []
    for index, line in enumerate(spec.lines):
        color = brand.color("accent") if line.highlight else brand.color("text")
        blocks.append(
            f"drawtext=textfile={texts.file(line.text)}:fontfile={title_font}:"
            f"fontsize={TITLE_SIZE}:fontcolor={color}:x=70:y={top + index * LINE_HEIGHT}:"
            "shadowcolor=black@0.6:shadowx=3:shadowy=3"
        )
    blocks.append(
        f"drawtext=textfile={texts.file(spec.program.upper())}:fontfile={body_font}:"
        f"fontsize=30:fontcolor={brand.color('highlight')}:x=72:y={HEIGHT - 80}"
    )
    return blocks


def build_thumbnail_command(spec: ThumbnailSpec, target: Path, workdir: Path) -> list[str]:
    texts = _Texts(workdir)
    brand = spec.brand
    background = brand.color("background")
    command = ["ffmpeg", "-nostdin", "-y", "-v", "error"]
    graph: list[str] = [f"color=c={background}:s={WIDTH}x{HEIGHT}:d=1[bg]"]
    inputs = 0
    if spec.has_video:
        command += [
            "-ss",
            f"{spec.frame_at_seconds:.3f}",
            *INPUT_RESTRICTIONS,
            "-i",
            str(spec.source),
        ]
        # Quadro do trecho à direita, coberto por uma faixa da cor da marca que some para a direita.
        graph.append(
            f"[{inputs}:v]scale=-2:{HEIGHT},crop=760:{HEIGHT},format=rgba,"
            "geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='255*clip(X/260,0,1)'[frame]"
        )
        graph.append("[bg][frame]overlay=W-w:0[base]")
        inputs += 1
    elif brand.icon is not None and brand.icon.exists():
        command += ["-i", str(brand.icon)]
        graph.append(f"[{inputs}:v]scale=430:-1,format=rgba[icon]")
        graph.append("[bg][icon]overlay=W-w-90:(H-h)/2[base]")
        inputs += 1
    else:
        graph.append("[bg]null[base]")
    graph.append("[base]" + ",".join(_text_blocks(texts, spec)) + ",format=yuvj420p[out]")
    script = workdir / "capa.txt"
    script.write_text(";\n".join(graph), encoding="utf-8")
    return [
        *command,
        "-filter_complex_script",
        str(script),
        "-map",
        "[out]",
        "-frames:v",
        "1",
        "-q:v",
        "3",
        str(target),
    ]


def render_thumbnail(spec: ThumbnailSpec, target: Path, workdir: Path, *, timeout: float) -> None:
    command = build_thumbnail_command(spec, target, workdir)
    try:
        subprocess.run(command, capture_output=True, text=True, check=True, timeout=timeout)  # noqa: S603
    except subprocess.TimeoutExpired as exc:
        raise RenderError("A geração da capa excedeu o tempo limite.") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.strip().splitlines()[-1] if exc.stderr.strip() else "sem detalhes"
        raise RenderError(f"O FFmpeg falhou ao gerar a capa ({detail[:200]}).") from exc


def inspect_thumbnail(target: Path, *, timeout: float = 60) -> dict[str, Any]:
    """Dimensão e tamanho que o YouTube aceita para capa personalizada."""
    probe = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_streams",
            str(target),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=timeout,
    )
    stream = (json.loads(probe.stdout).get("streams") or [{}])[0]
    size = target.stat().st_size
    problems = []
    if (stream.get("width"), stream.get("height")) != (WIDTH, HEIGHT):
        problems.append(f"Capa em {stream.get('width')}x{stream.get('height')}, esperada 1280x720.")
    if size > MAX_BYTES:
        problems.append("A capa passa de 2 MB.")
    return {"passed": not problems, "size_bytes": size, "problems": problems}
