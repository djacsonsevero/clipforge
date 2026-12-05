"""Texto e montagem da capa, sem executar o FFmpeg."""

from pathlib import Path

from clipforge_core.domain.thumbnail import ThumbnailLine, thumbnail_lines, thumbnail_words
from clipforge_video import Brand, ThumbnailSpec
from clipforge_video.thumbnail import build_thumbnail_command


def test_suggested_words_and_keyword_are_used() -> None:
    words, keyword = thumbnail_words("Ela recebeu uma CARTA", "carta", fallback_title="Título")
    assert words == ["Ela", "recebeu", "uma", "CARTA"]
    assert keyword == "CARTA"


def test_bad_suggestion_falls_back_to_the_title() -> None:
    words, keyword = thumbnail_words("", "x", fallback_title="A carta: o que a avó escreveu depois")
    assert words == ["A", "carta", "o", "que", "a"]
    assert keyword is None
    too_long = " ".join(["palavra"] * 9)
    assert len(thumbnail_words(too_long, "", fallback_title="Um dois três")[0]) == 3


def test_keyword_gets_its_own_highlighted_line() -> None:
    lines = thumbnail_lines(["Ela", "recebeu", "uma", "carta", "do", "além"], "carta")
    assert lines == [
        ThumbnailLine("ELA RECEBEU", False),
        ThumbnailLine("UMA", False),
        ThumbnailLine("CARTA", True),
        ThumbnailLine("DO ALÉM", False),
    ]
    assert all(not line.highlight for line in thumbnail_lines(["sem", "destaque"], None))


def test_command_uses_the_brand_and_keeps_text_in_files(tmp_path: Path) -> None:
    spec = ThumbnailSpec(
        source=tmp_path / "origem.mp4",
        has_video=True,
        frame_at_seconds=42.5,
        lines=[ThumbnailLine('"ASPAS": TESTE', False), ThumbnailLine("CARTA", True)],
        program="Programa",
        brand=Brand(colors={"accent": "#E8C26A"}),
    )
    command = build_thumbnail_command(spec, tmp_path / "capa.jpg", tmp_path)
    graph = (tmp_path / "capa.txt").read_text(encoding="utf-8")
    assert "ASPAS" not in " ".join(command)
    assert "0xE8C26A" in graph
    assert "s=1280x720" in graph
    assert command[command.index("-ss") + 1] == "42.500"
    assert command[command.index("-frames:v") + 1] == "1"
