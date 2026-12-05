"""Execução do plano de corte com FFmpeg: abertura, corte, marca, encerramento e loudness.

O arquivo de origem é tratado como não confiável (os mesmos limites de formato da extração de
áudio). Os textos vão para o FFmpeg por arquivo (`textfile`), nunca pela linha de comando, para
que um título com aspas ou dois-pontos não altere o filtro.
"""

import json
import re
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from clipforge_core.domain.catalog import CatalogPermanentError
from clipforge_core.domain.editing import (
    INTRO_MS,
    OUTRO_MS,
    Segment,
    output_duration_ms,
    wrap_text,
)

WIDTH = 1920
HEIGHT = 1080
FPS = 30
INTRO_SECONDS = INTRO_MS / 1000
OUTRO_SECONDS = OUTRO_MS / 1000
CREDIT_SECONDS = 10.0
TARGET_LUFS = -14.0
TARGET_TRUE_PEAK = -1.5
TARGET_LRA = 11.0
# Tolerâncias da checagem técnica do arquivo final.
LUFS_TOLERANCE = 1.5
MAX_TRUE_PEAK = -0.5
DURATION_TOLERANCE_S = 1.5

INPUT_RESTRICTIONS = [
    "-format_whitelist",
    "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mp3,wav,flac,ogg,aac",
    "-protocol_whitelist",
    "file",
]
FONT_CANDIDATES = {
    "title": [
        "/usr/share/fonts/truetype/montserrat/Montserrat-ExtraBold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
    "body": [
        "/usr/share/fonts/opentype/inter/Inter-SemiBold.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
}
HEX_COLOR = re.compile(r"^#?([0-9a-fA-F]{6})$")
NEUTRAL_COLORS = {
    "background": "#111318",
    "accent": "#F5A524",
    "highlight": "#B8BDC7",
    "text": "#FFFFFF",
}


def has_motion_video(path: Path, *, timeout: float = 120) -> bool:
    """Vídeo de verdade; a capa embutida num MP3 aparece como vídeo, mas é uma imagem só."""
    completed = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "ffprobe",
            "-v",
            "error",
            *INPUT_RESTRICTIONS,
            "-print_format",
            "json",
            "-show_streams",
            "-select_streams",
            "v",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )
    try:
        streams = json.loads(completed.stdout or "{}").get("streams", [])
    except ValueError:
        return False
    return any(not stream.get("disposition", {}).get("attached_pic") for stream in streams)


class RenderError(CatalogPermanentError):
    """O FFmpeg não conseguiu gerar o vídeo; repetir com o mesmo plano não resolve."""


def _font(kind: str) -> str:
    for candidate in FONT_CANDIDATES[kind]:
        if Path(candidate).exists():
            return candidate
    return FONT_CANDIDATES[kind][-1]


def _color(value: str | None, fallback: str) -> str:
    """Cor em 0xRRGGBB para o FFmpeg; valores inválidos voltam para a identidade neutra."""
    match = HEX_COLOR.match(value or "") or HEX_COLOR.match(fallback)
    assert match is not None
    return f"0x{match.group(1).upper()}"


@dataclass(frozen=True)
class Brand:
    colors: dict[str, str] = field(default_factory=dict)
    icon: Path | None = None
    name: str | None = None

    def color(self, key: str) -> str:
        return _color(self.colors.get(key), NEUTRAL_COLORS[key])


@dataclass(frozen=True)
class RenderSpec:
    source: Path
    has_video: bool
    segments: Sequence[Segment]
    title: str
    context: str
    program: str
    credit: str
    outro: str
    call_to_action: str | None = None
    disclaimer: str | None = None
    brand: Brand = field(default_factory=Brand)
    # Capítulos no tempo do trecho principal, em segundos: (início, título).
    chapters: Sequence[tuple[float, str]] = ()

    @property
    def main_seconds(self) -> float:
        return output_duration_ms(self.segments) / 1000

    @property
    def total_seconds(self) -> float:
        return INTRO_SECONDS + self.main_seconds + OUTRO_SECONDS


@dataclass
class _Texts:
    """Grava cada texto num arquivo do diretório de trabalho e devolve o caminho."""

    workdir: Path
    count: int = 0

    def file(self, text: str) -> str:
        self.count += 1
        path = self.workdir / f"texto-{self.count}.txt"
        path.write_text(text, encoding="utf-8")
        return str(path)


def _drawtext(
    texts: _Texts,
    text: str,
    *,
    font: str,
    size: int,
    color: str,
    y: str,
    x: str = "(w-text_w)/2",
    enable: str | None = None,
    box: bool = False,
) -> str:
    parts = [
        f"textfile={texts.file(text)}",
        f"fontfile={font}",
        f"fontsize={size}",
        f"fontcolor={color}",
        f"x={x}",
        f"y={y}",
    ]
    if box:
        parts += ["box=1", "boxcolor=black@0.55", "boxborderw=16"]
    if enable:
        parts.append(f"enable='{enable}'")
    return "drawtext=" + ":".join(parts)


def _lines(
    texts: _Texts,
    lines: Sequence[str],
    *,
    font: str,
    size: int,
    color: str,
    top: int,
    spacing: float = 1.3,
) -> list[str]:
    return [
        _drawtext(
            texts, line, font=font, size=size, color=color, y=str(top + round(i * size * spacing))
        )
        for i, line in enumerate(lines)
    ]


def _card(
    texts: _Texts, spec: RenderSpec, label: str, seconds: float, blocks: list[str]
) -> list[str]:
    """Um cartão de fundo da marca, com áudio mudo da mesma duração."""
    background = spec.brand.color("background")
    chain = ",".join(blocks) if blocks else "null"
    fade = "fade=t=in:d=0.6" if label == "intro" else f"fade=t=out:st={seconds - 0.8:.2f}:d=0.8"
    return [
        f"color=c={background}:s={WIDTH}x{HEIGHT}:r={FPS}:d={seconds:.2f},{chain},{fade},"
        f"format=yuv420p,setsar=1[v{label}]",
        f"anullsrc=r=48000:cl=stereo:d={seconds:.2f}[a{label}]",
    ]


def _intro(texts: _Texts, spec: RenderSpec) -> list[str]:
    title_font, body_font = _font("title"), _font("body")
    brand = spec.brand
    title = wrap_text(spec.title, width=34, max_lines=3)
    context = wrap_text(spec.context, width=70, max_lines=3)
    blocks = _lines(texts, title, font=title_font, size=78, color=brand.color("text"), top=250)
    context_top = 250 + len(title) * 102 + 60
    blocks += _lines(
        texts, context, font=body_font, size=40, color=brand.color("highlight"), top=context_top
    )
    blocks.append(
        _drawtext(
            texts,
            f"Trecho de {spec.program}",
            font=body_font,
            size=38,
            color=brand.color("accent"),
            y=str(context_top + len(context) * 52 + 50),
        )
    )
    if spec.disclaimer:
        blocks.append(
            _drawtext(
                texts,
                spec.disclaimer,
                font=body_font,
                size=28,
                color=brand.color("highlight"),
                y=str(HEIGHT - 110),
            )
        )
    return _card(texts, spec, "intro", INTRO_SECONDS, blocks)


def _outro(texts: _Texts, spec: RenderSpec) -> list[str]:
    title_font, body_font = _font("title"), _font("body")
    brand = spec.brand
    blocks = _lines(
        texts,
        wrap_text(spec.outro, width=40, max_lines=2),
        font=title_font,
        size=64,
        color=brand.color("text"),
        top=380,
    )
    if spec.call_to_action:
        blocks += _lines(
            texts,
            wrap_text(spec.call_to_action, width=70, max_lines=2),
            font=body_font,
            size=38,
            color=brand.color("accent"),
            top=600,
        )
    return _card(texts, spec, "outro", OUTRO_SECONDS, blocks)


def _chapter_blocks(texts: _Texts, spec: RenderSpec, *, top: int) -> list[str]:
    """O capítulo atual, abaixo do título, trocando conforme o vídeo avança."""
    blocks = []
    starts = [start for start, _ in spec.chapters]
    for index, (start, title) in enumerate(spec.chapters):
        end = starts[index + 1] if index + 1 < len(starts) else spec.main_seconds + 1
        blocks.append(
            _drawtext(
                texts,
                wrap_text(title, width=60, max_lines=1)[0] if title.strip() else " ",
                font=_font("body"),
                size=40,
                color=spec.brand.color("accent"),
                y=str(top),
                enable=f"between(t,{start:.2f},{end:.2f})",
            )
        )
    return blocks


def _cut_parts(prefix: str, stream: str, segments: Sequence[Segment], kind: str) -> list[str]:
    """Separa cada trecho mantido e junta tudo de novo, sem os silêncios longos."""
    origin = segments[0].start_ms
    count = len(segments)
    split = "asplit" if kind == "a" else "split"
    trim = "atrim" if kind == "a" else "trim"
    pts = "asetpts" if kind == "a" else "setpts"
    parts = [f"[{stream}]{split}={count}" + "".join(f"[{prefix}s{i}]" for i in range(count))]
    for index, segment in enumerate(segments):
        start = (segment.start_ms - origin) / 1000
        end = (segment.end_ms - origin) / 1000
        parts.append(
            f"[{prefix}s{index}]{trim}=start={start:.3f}:end={end:.3f},{pts}=PTS-STARTPTS"
            f"[{prefix}t{index}]"
        )
    joined = "".join(f"[{prefix}t{i}]" for i in range(count))
    flags = "v=0:a=1" if kind == "a" else "v=1:a=0"
    parts.append(f"{joined}concat=n={count}:{flags}[{prefix}cut]")
    return parts


def _loudnorm(measured: dict[str, Any] | None) -> str:
    base = f"loudnorm=I={TARGET_LUFS}:TP={TARGET_TRUE_PEAK}:LRA={TARGET_LRA}"
    if not measured:
        return base
    return (
        f"{base}:measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
        f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
        f":offset={measured['target_offset']}:linear=true"
    )


def _source_args(spec: RenderSpec) -> list[str]:
    first, last = spec.segments[0], spec.segments[-1]
    return [
        "-ss",
        f"{first.start_ms / 1000:.3f}",
        "-to",
        f"{last.end_ms / 1000:.3f}",
        *INPUT_RESTRICTIONS,
        "-i",
        str(spec.source),
    ]


def build_command(
    spec: RenderSpec, target: Path, workdir: Path, measured: dict[str, Any] | None
) -> list[str]:
    texts = _Texts(workdir)
    title_font, body_font = _font("title"), _font("body")
    brand = spec.brand
    main = spec.main_seconds
    command = ["ffmpeg", "-nostdin", "-y", "-v", "error", *_source_args(spec)]
    icon_input = None
    if brand.icon is not None and brand.icon.exists():
        command += ["-loop", "1", "-framerate", str(FPS), "-i", str(brand.icon)]
        icon_input = 1

    graph = _cut_parts("a", "0:a", spec.segments, "a")
    graph.append(
        f"[acut]{_loudnorm(measured)},aresample=48000,aformat=channel_layouts=stereo,"
        f"asplit=2[amain][awave]"
    )
    if spec.has_video:
        graph += _cut_parts("v", "0:v", spec.segments, "v")
        graph.append(
            f"[vcut]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
            f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color={brand.color('background')},"
            f"fps={FPS},setsar=1[vbase]"
        )
        graph.append("[awave]anullsink")
    else:
        # Fonte só de áudio: fundo da marca, título e a forma de onda da fala.
        title = wrap_text(spec.title, width=40, max_lines=2)
        title_blocks = _lines(
            texts, title, font=title_font, size=60, color=brand.color("text"), top=200
        )
        title_blocks += _chapter_blocks(texts, spec, top=200 + len(title) * 78 + 50)
        # A fala normalizada tem amplitude baixa; a raiz cúbica deixa a onda visível.
        graph.append(
            f"[awave]showwaves=s=1500x320:mode=cline:scale=cbrt:draw=full:rate={FPS}:"
            f"colors={brand.color('highlight')}[waves]"
        )
        graph.append(
            f"color=c={brand.color('background')}:s={WIDTH}x{HEIGHT}:r={FPS}:d={main:.3f},"
            + ",".join(title_blocks)
            + "[bg]"
        )
        graph.append("[bg][waves]overlay=(W-w)/2:H-h-230:shortest=1,setsar=1[vbase]")

    credit = _drawtext(
        texts,
        spec.credit,
        font=body_font,
        size=30,
        color=brand.color("text"),
        x="60",
        y=f"{HEIGHT - 120}",
        box=True,
        enable=f"lt(t,{CREDIT_SECONDS})+gt(t,{max(main - CREDIT_SECONDS, 0):.2f})",
    )
    if icon_input is not None:
        graph.append(
            f"[{icon_input}:v]scale={round(WIDTH * 0.06)}:-1,format=rgba,"
            f"colorchannelmixer=aa=0.6[icon]"
        )
        graph.append(f"[vbase][icon]overlay=W-w-40:40:shortest=1,{credit},format=yuv420p[vmain]")
    else:
        graph.append(f"[vbase]{credit},format=yuv420p[vmain]")

    graph += _intro(texts, spec)
    graph += _outro(texts, spec)
    graph.append("[vintro][aintro][vmain][amain][voutro][aoutro]concat=n=3:v=1:a=1[v][a]")

    script = workdir / "filtros.txt"
    script.write_text(";\n".join(graph), encoding="utf-8")
    return [
        *command,
        "-filter_complex_script",
        str(script),
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "21",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
        "-g",
        str(FPS * 2),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        "-progress",
        "pipe:1",
        "-nostats",
        str(target),
    ]


def measure_loudness(spec: RenderSpec, workdir: Path, *, timeout: float) -> dict[str, Any]:
    """Primeira passada do loudnorm, só no áudio do corte, já sem os silêncios longos."""
    graph = _cut_parts("a", "0:a", spec.segments, "a")
    graph.append(
        f"[acut]loudnorm=I={TARGET_LUFS}:TP={TARGET_TRUE_PEAK}:LRA={TARGET_LRA}"
        ":print_format=json[out]"
    )
    script = workdir / "medicao.txt"
    script.write_text(";\n".join(graph), encoding="utf-8")
    try:
        completed = subprocess.run(  # noqa: S603
            [  # noqa: S607
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                *_source_args(spec),
                "-filter_complex_script",
                str(script),
                "-map",
                "[out]",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RenderError("A medição de loudness excedeu o tempo limite.") from exc
    except subprocess.CalledProcessError as exc:
        raise RenderError("Não foi possível medir o áudio do corte.") from exc
    stderr = completed.stderr
    start, end = stderr.rfind("{"), stderr.rfind("}")
    if start < 0 or end < start:
        raise RenderError("O FFmpeg não informou a medição de loudness.")
    data: dict[str, Any] = json.loads(stderr[start : end + 1])
    return data


def render(
    spec: RenderSpec,
    target: Path,
    workdir: Path,
    *,
    timeout: float,
    on_progress: Callable[[float], None] | None = None,
) -> None:
    """Gera o MP4 final. O progresso vem do próprio FFmpeg (`-progress`)."""
    measured = measure_loudness(spec, workdir, timeout=timeout)
    command = build_command(spec, target, workdir, measured)
    deadline = time.monotonic() + timeout
    total_us = spec.total_seconds * 1_000_000
    with subprocess.Popen(  # noqa: S603
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        assert process.stdout is not None
        for line in process.stdout:
            if time.monotonic() > deadline:
                process.kill()
                raise RenderError("A geração do vídeo excedeu o tempo limite.")
            key, _, value = line.strip().partition("=")
            if key == "out_time_us" and value.isdigit() and on_progress is not None:
                on_progress(min(int(value) / total_us, 1.0))
        stderr = process.stderr.read() if process.stderr else ""
        if process.wait() != 0:
            target.unlink(missing_ok=True)
            detail = stderr.strip().splitlines()[-1] if stderr.strip() else "sem detalhes"
            raise RenderError(f"O FFmpeg falhou ao gerar o vídeo ({detail[:200]}).")


@dataclass(frozen=True)
class QcReport:
    passed: bool
    width: int | None
    height: int | None
    video_codec: str | None
    audio_codec: str | None
    duration_seconds: float | None
    integrated_lufs: float | None
    true_peak_db: float | None
    problems: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "width": self.width,
            "height": self.height,
            "video_codec": self.video_codec,
            "audio_codec": self.audio_codec,
            "duration_seconds": self.duration_seconds,
            "integrated_lufs": self.integrated_lufs,
            "true_peak_db": self.true_peak_db,
            "problems": self.problems,
        }


SUMMARY_LUFS = re.compile(r"I:\s+(-?\d+(?:\.\d+)?)\s+LUFS")
SUMMARY_PEAK = re.compile(r"Peak:\s+(-?\d+(?:\.\d+)?|-inf)\s+dBFS")


def inspect_output(target: Path, *, expected_seconds: float, timeout: float) -> QcReport:
    """Checagem técnica do arquivo final, medida no próprio arquivo e não no plano."""
    probe = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(target),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=timeout,
    )
    payload = json.loads(probe.stdout)
    streams = payload.get("streams", [])
    video: dict[str, Any] = next(
        (item for item in streams if item.get("codec_type") == "video"), {}
    )
    audio: dict[str, Any] = next(
        (item for item in streams if item.get("codec_type") == "audio"), {}
    )
    duration_text = payload.get("format", {}).get("duration")
    duration = float(duration_text) if duration_text else None

    loudness = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-i",
            str(target),
            "-map",
            "0:a:0",
            "-af",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    ).stderr
    summary = loudness[loudness.rfind("Summary:") :] if "Summary:" in loudness else ""
    lufs_match = SUMMARY_LUFS.search(summary)
    peak_match = SUMMARY_PEAK.search(summary)
    lufs = float(lufs_match.group(1)) if lufs_match else None
    peak = float(peak_match.group(1)) if peak_match and peak_match.group(1) != "-inf" else None

    problems: list[str] = []
    if (video.get("width"), video.get("height")) != (WIDTH, HEIGHT):
        problems.append(
            f"Resolução {video.get('width')}x{video.get('height')}, esperada 1920x1080."
        )
    if video.get("codec_name") != "h264":
        problems.append("O vídeo não está em H.264.")
    if audio.get("codec_name") != "aac":
        problems.append("O áudio não está em AAC.")
    if duration is None or abs(duration - expected_seconds) > DURATION_TOLERANCE_S:
        problems.append(f"Duração {duration} s, esperada {expected_seconds:.1f} s.")
    # A abertura e o encerramento são mudos e puxam a média para baixo; a tolerância cobre isso.
    if lufs is None or abs(lufs - TARGET_LUFS) > LUFS_TOLERANCE:
        problems.append(f"Loudness {lufs} LUFS, esperado {TARGET_LUFS} ± {LUFS_TOLERANCE}.")
    if peak is not None and peak > MAX_TRUE_PEAK:
        problems.append(f"Pico de {peak} dBFS, acima de {MAX_TRUE_PEAK}.")
    return QcReport(
        passed=not problems,
        width=video.get("width"),
        height=video.get("height"),
        video_codec=video.get("codec_name"),
        audio_codec=audio.get("codec_name"),
        duration_seconds=duration,
        integrated_lufs=lufs,
        true_peak_db=peak,
        problems=problems,
    )
