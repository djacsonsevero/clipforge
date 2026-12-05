"""Legendas a partir das palavras, no tempo do vídeo final."""

from itertools import pairwise

from clipforge_core.domain import captions
from clipforge_core.domain.clips import Word
from clipforge_core.domain.editing import Segment


def words(text: str, *, start_ms: int = 0, step_ms: int = 400) -> list[Word]:
    result = []
    for index, item in enumerate(text.split()):
        begin = start_ms + index * step_ms
        result.append(Word(begin, begin + step_ms - 50, item, 0.9, item.lower()))
    return result


def test_sentences_become_separate_cues_with_the_offset() -> None:
    spoken = words("Primeira frase curta. Segunda frase também curta.")
    cues = captions.caption_cues(spoken, [Segment(0, 10_000)], offset_ms=7_000)
    assert [cue.lines for cue in cues] == [
        ("Primeira frase curta.",),
        ("Segunda frase também curta.",),
    ]
    assert cues[0].start_ms == 7_000
    assert cues[1].start_ms == 7_000 + 3 * 400


def test_long_text_is_split_into_balanced_lines_and_cues() -> None:
    text = " ".join(["palavra"] * 30)
    cues = captions.caption_cues(words(text), [Segment(0, 20_000)])
    for cue in cues:
        assert len(cue.lines) <= captions.MAX_LINES
        assert all(len(line) <= captions.MAX_LINE_CHARS for line in cue.lines)
        assert cue.end_ms - cue.start_ms <= captions.MAX_CUE_MS
    assert sum(len(" ".join(cue.lines).split()) for cue in cues) == 30


def test_removed_silence_is_skipped_and_cues_never_overlap() -> None:
    before = words("Antes da pausa.", start_ms=0)
    after = words("Depois da pausa.", start_ms=5_000)
    segments = [Segment(0, 1_500), Segment(4_700, 6_500)]
    cues = captions.caption_cues(before + after, segments)
    assert cues[1].start_ms == 1_500 + 300
    assert all(a.end_ms <= b.start_ms for a, b in pairwise(cues))


def test_srt_and_vtt_formats() -> None:
    cues = [
        captions.Cue(7_000, 9_500, ("Olá,", "mundo.")),
        captions.Cue(3_725_001, 3_726_000, ("Fim",)),
    ]
    srt = captions.to_srt(cues)
    assert srt.startswith("1\n00:00:07,000 --> 00:00:09,500\nOlá,\nmundo.\n\n2\n01:02:05,001")
    vtt = captions.to_vtt(cues)
    assert vtt.startswith("WEBVTT\n\n00:00:07.000 --> 00:00:09.500\nOlá,\nmundo.")
    assert captions.to_srt([]) == ""
