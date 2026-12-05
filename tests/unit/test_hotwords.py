"""Glossário do perfil como dica de vocabulário para o Whisper."""

from clipforge_transcription.engine import HOTWORDS_MAX_CHARS, hotwords


def test_glossary_becomes_a_short_hint() -> None:
    assert hotwords(["Chico Xavier", "  Allan   Kardec ", ""]) == "Chico Xavier, Allan Kardec"
    assert hotwords([]) is None


def test_hint_is_capped_without_cutting_a_term() -> None:
    terms = [f"Termo número {n}" for n in range(100)]
    hint = hotwords(terms)
    assert hint is not None
    assert len(hint) <= HOTWORDS_MAX_CHARS
    assert hint.split(", ")[-1].startswith("Termo número")
