"""Títulos, descrição com crédito e medidor de autenticidade."""

from clipforge_core.domain import metadata
from clipforge_core.domain.metadata import Credit, RecentClip


def test_title_options_keep_main_first_and_drop_bad_ones() -> None:
    options = metadata.title_options(
        "Ela recebeu uma carta",
        ["", "ela recebeu uma CARTA", "Outro ângulo", "x" * 150, "A", "B", "C"],
    )
    assert options[0] == "Ela recebeu uma carta"
    assert "ela recebeu uma CARTA" not in options
    assert all(len(title) <= metadata.MAX_TITLE_CHARS for title in options)
    assert len(options) == metadata.MAX_TITLE_OPTIONS


def test_description_has_chapters_credit_and_license() -> None:
    text = metadata.build_description(
        summary="Resumo do corte.",
        chapters_text="0:00 Começo\n1:15 Meio",
        credit=Credit("Programa", "Episódio 10", "https://exemplo.org/ep10", "Licença CC BY-SA."),
        disclaimer="Relato pessoal.",
        call_to_action="Inscreva-se.",
    )
    assert text.startswith("Resumo do corte.")
    assert "Capítulos:\n0:00 Começo" in text
    assert "Trecho do episódio “Episódio 10”, de Programa." in text
    assert "Episódio completo: https://exemplo.org/ep10" in text
    assert text.index("Licença CC BY-SA.") < text.index("Inscreva-se.")


def test_description_respects_the_youtube_limit() -> None:
    text = metadata.build_description(
        summary="",
        chapters_text="\n".join(f"{n}:00 Capítulo longo {n}" for n in range(600)),
        credit=Credit("P", "E", None, "L"),
        disclaimer=None,
        call_to_action=None,
    )
    assert len(text) <= metadata.MAX_DESCRIPTION_CHARS


def test_authenticity_flags_repetition() -> None:
    recent = [
        RecentClip("Ela recebeu uma carta psicografada da avó", "v1", "Programa A"),
        RecentClip("Outro relato", "v1", "Programa A"),
        RecentClip("Mais um relato", "v1", "Programa A"),
        RecentClip("Relato diferente", "v2", "Programa A"),
    ]
    report = metadata.authenticity(
        "A carta psicografada que a avó enviou", "v1", "Programa A", recent
    )
    assert report.score < 70
    assert len(report.warnings) == 3
    clean = metadata.authenticity("Assunto novo", "v9", "Programa B", recent)
    assert clean.score == 100
    assert metadata.authenticity("Qualquer", "v1", "P", []).compared == 0
