"""Plano de edição e comando do FFmpeg, sem executar nada (docs/adr/0011)."""

from pathlib import Path

import pytest

from clipforge_core.domain import editing
from clipforge_core.domain.clip_state import advance_clip
from clipforge_core.domain.clips import Word
from clipforge_core.domain.editing import Segment
from clipforge_core.domain.enums import ClipStatus
from clipforge_core.domain.video_state import InvalidTransitionError
from clipforge_video import Brand, RenderSpec
from clipforge_video.render import build_command


def word(start: int, end: int, text: str = "fala") -> Word:
    return Word(start, end, text, 0.9, text)


# Silêncios


def test_long_pauses_are_shortened_and_short_ones_kept() -> None:
    words = [word(0, 900), word(1_000, 2_000), word(5_000, 6_000), word(6_300, 7_000)]
    segments = editing.plan_segments(words, 0, 7_200)
    # A pausa de 3 s vira 0,6 s; a de 0,1 s e a de 0,3 s ficam como estão.
    assert segments == [Segment(0, 2_300), Segment(4_700, 7_200)]
    assert editing.output_duration_ms(segments) == 7_200 - 2_400


def test_cut_without_long_pauses_is_a_single_segment() -> None:
    words = [word(0, 900), word(1_000, 2_000)]
    assert editing.plan_segments(words, 0, 2_000) == [Segment(0, 2_000)]
    assert editing.plan_segments([], 100, 500) == [Segment(100, 500)]


def test_time_mapping_skips_removed_silence() -> None:
    segments = [Segment(0, 2_300), Segment(4_700, 7_200)]
    assert editing.map_time(segments, 1_000) == 1_000
    assert editing.map_time(segments, 3_000) == 2_300  # dentro do silêncio cortado
    assert editing.map_time(segments, 5_000) == 2_300 + 300
    assert editing.map_time(segments, 9_000) == 4_800


def test_chapters_follow_the_edit_and_the_intro() -> None:
    segments = [Segment(10_000, 12_300), Segment(14_700, 30_000)]
    chapters = [
        {"title": "Começo", "start_ms": 0},
        {"title": "Depois da pausa", "start_ms": 5_000},
    ]
    remapped = editing.remap_chapters(chapters, 10_000, segments, intro_ms=editing.INTRO_MS)
    assert remapped[0]["start_ms"] == 0
    assert remapped[1]["start_ms"] == editing.INTRO_MS + 2_300 + 300
    assert remapped[1]["title"] == "Depois da pausa"


def test_youtube_chapter_format() -> None:
    text = editing.youtube_chapters(
        [
            {"title": "Abertura", "start_ms": 0},
            {"title": "O  relato\\n", "start_ms": 75_000},
            {"title": "Longo", "start_ms": 3_725_000},
        ]
    )
    assert text.splitlines() == ["0:00 Abertura", "1:15 O relato\\n", "1:02:05 Longo"]


# Textos na tela


def test_overlay_text_drops_control_characters() -> None:
    assert editing.clean_overlay_text("Linha\nnova\t e\x00 fim") == "Linha nova e fim"
    assert editing.clean_overlay_text("a" * 10, max_length=5) == "aaaa…"


def test_wrap_text_breaks_by_words_and_truncates() -> None:
    lines = editing.wrap_text("um dois três quatro cinco seis", width=10, max_lines=2)
    assert lines == ["um dois", "três…"]
    assert editing.wrap_text("curto", width=10, max_lines=2) == ["curto"]


# Estados do corte


def test_clip_state_machine() -> None:
    status = advance_clip(ClipStatus.EDITING, ClipStatus.RENDERED, ClipStatus.READY_FOR_REVIEW)
    assert status is ClipStatus.READY_FOR_REVIEW
    assert advance_clip(ClipStatus.FAILED, ClipStatus.EDITING) is ClipStatus.EDITING
    with pytest.raises(InvalidTransitionError):
        advance_clip(ClipStatus.EDITING, ClipStatus.PUBLISHED)
    with pytest.raises(InvalidTransitionError):
        advance_clip(ClipStatus.PUBLISHED, ClipStatus.EDITING)


# Comando do FFmpeg


def spec(tmp_path: Path, **overrides: object) -> RenderSpec:
    values: dict[str, object] = {
        "source": tmp_path / "origem.mp3",
        "has_video": False,
        "segments": [Segment(10_000, 20_000), Segment(23_000, 40_000)],
        "title": 'Título com "aspas": e dois-pontos',
        "context": "Contexto do corte.",
        "program": "Programa",
        "credit": "Trecho de “Episódio”, de Programa",
        "outro": "Episódio completo: Programa",
        "call_to_action": "Inscreva-se.",
        "disclaimer": "Relato pessoal.",
        "brand": Brand(colors={"background": "#14112B", "accent": "inválida"}),
    }
    values.update(overrides)
    return RenderSpec(**values)  # type: ignore[arg-type]


def test_command_keeps_texts_out_of_the_filter(tmp_path: Path) -> None:
    current = spec(tmp_path)
    command = build_command(current, tmp_path / "saida.mp4", tmp_path, measured=None)
    graph = (tmp_path / "filtros.txt").read_text(encoding="utf-8")
    assert "aspas" not in " ".join(command)
    assert "aspas" not in graph
    assert "textfile=" in graph
    texts = [path.read_text(encoding="utf-8") for path in tmp_path.glob("texto-*.txt")]
    assert any("aspas" in text for text in texts)
    # Cor inválida volta para a identidade neutra; a válida é usada.
    assert "0x14112B" in graph
    assert "0xF5A524" in graph
    # Dois trechos: os silêncios longos saem antes de juntar.
    assert "concat=n=2:v=0:a=1" in graph
    assert "showwaves" in graph
    assert "concat=n=3:v=1:a=1" in graph
    assert command[command.index("-ss") + 1] == "10.000"
    assert command[command.index("-to") + 1] == "40.000"
    assert current.total_seconds == pytest.approx(7 + 27 + 5)


def test_video_source_is_scaled_into_16_9(tmp_path: Path) -> None:
    build_command(spec(tmp_path, has_video=True), tmp_path / "saida.mp4", tmp_path, measured=None)
    graph = (tmp_path / "filtros.txt").read_text(encoding="utf-8")
    assert "force_original_aspect_ratio=decrease" in graph
    assert "pad=1920:1080" in graph
    assert "showwaves" not in graph


def test_measured_loudness_switches_to_linear_normalization(tmp_path: Path) -> None:
    measured = {
        "input_i": "-20.1",
        "input_tp": "-3.0",
        "input_lra": "6.0",
        "input_thresh": "-30.5",
        "target_offset": "0.2",
    }
    build_command(spec(tmp_path), tmp_path / "saida.mp4", tmp_path, measured=measured)
    graph = (tmp_path / "filtros.txt").read_text(encoding="utf-8")
    assert "measured_I=-20.1" in graph
    assert "linear=true" in graph


def test_current_chapter_is_shown_while_it_lasts(tmp_path: Path) -> None:
    current = spec(tmp_path, chapters=[(0.0, "Começo"), (12.5, "Meio")])
    build_command(current, tmp_path / "saida.mp4", tmp_path, measured=None)
    graph = (tmp_path / "filtros.txt").read_text(encoding="utf-8")
    assert "between(t,0.00,12.50)" in graph
    assert "between(t,12.50,28.00)" in graph
    assert "scale=cbrt" in graph
    texts = [path.read_text(encoding="utf-8") for path in tmp_path.glob("texto-*.txt")]
    assert "Meio" in texts


def test_main_chapters_start_after_the_intro() -> None:
    from clipforge_worker.tasks.editing import main_chapters

    chapters = [{"title": "A", "start_ms": 0}, {"title": "B", "start_ms": 19_000}]
    assert main_chapters(chapters) == [(0.0, "A"), (12.0, "B")]
