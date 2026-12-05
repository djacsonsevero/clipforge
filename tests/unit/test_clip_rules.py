"""Regras da seleção de cortes: o modelo sugere, estas funções decidem (docs/adr/0009)."""

from itertools import pairwise
from typing import Any

import pytest

from clipforge_core.domain import clips
from clipforge_core.domain.clips import (
    Block,
    DiscardReason,
    PolicyRule,
    RawCandidate,
    Span,
    Word,
)
from clipforge_core.domain.enums import (
    CandidateStatus,
    CandidateTier,
    PolicyAction,
)
from clipforge_core.domain.transcript import TranscriptSegmentData, TranscriptWord

RULES = {
    "SEXUAL_CONTENT_MINORS": PolicyRule(PolicyAction.BLOCK, is_hard_block=True),
    "SEXUAL_CONTENT": PolicyRule(PolicyAction.BLOCK),
    "GRAPHIC_VIOLENCE": PolicyRule(PolicyAction.FLAG),
    "HEALTH_MISINFORMATION": PolicyRule(PolicyAction.FLAG),
}

# Uma fala de 60 s, em frases de dez palavras: 400 ms por palavra e 1 s de pausa entre frases.
SENTENCES = [
    "Ninguém esperava o que aconteceu naquela manhã de domingo na cidade.",
    "O pastor subiu ao púlpito e anunciou uma decisão muito difícil.",
    "Ele disse que a igreja ia abrir as portas para todos.",
    "Os fiéis ficaram em silêncio por alguns segundos antes de reagir.",
    "Então uma senhora levantou e começou a aplaudir sem parar ali.",
    "No fim todos choraram juntos e a decisão mudou o bairro.",
]


def make_words(sentences: list[str] = SENTENCES, *, start_ms: int = 0) -> list[Word]:
    words: list[Word] = []
    clock = start_ms
    for sentence in sentences:
        for text in sentence.split():
            words.append(Word(clock, clock + 350, text, 0.9, clips.normalize_token(text)))
            clock += 400
        clock += 1000
    return words


def make_segments(sentences: list[str] = SENTENCES) -> list[TranscriptSegmentData]:
    words = make_words(sentences)
    segments: list[TranscriptSegmentData] = []
    index = 0
    for sentence in sentences:
        size = len(sentence.split())
        part = words[index : index + size]
        index += size
        segments.append(
            TranscriptSegmentData(
                start_ms=part[0].start_ms,
                end_ms=part[-1].end_ms,
                text=sentence,
                confidence=0.9,
                words=tuple(
                    TranscriptWord(w.start_ms, w.end_ms, w.text, w.confidence) for w in part
                ),
            )
        )
    return segments


def whole_block(words: list[Word]) -> Block:
    return Block(0, words[0].start_ms, words[-1].end_ms, 0, len(words), "")


def raw(**overrides: Any) -> RawCandidate:
    item: dict[str, Any] = {
        "moment_type": "STORY",
        "title": "A decisão que mudou o bairro",
        "summary": "Um pastor abre a igreja a todos e o bairro muda.",
        "start_quote": "Ninguém esperava o que aconteceu",
        "end_quote": "a decisão mudou o bairro",
        "chapters": [],
        "reason": "história completa",
        "scores": {"semantic": 90, "retention": 85, "completeness": 90, "emotional": 80},
        "claims": [],
        "sensitivity": [],
    }
    item.update(overrides)
    return RawCandidate.from_response(item)


def evaluate(candidate: RawCandidate, words: list[Word] | None = None, **limits: Any) -> Any:
    words = words or make_words()
    options = {"min_ms": 30_000, "max_ms": 90_000, "min_score": 60, "rules": RULES}
    options.update(limits)
    return clips.evaluate(candidate, words, whole_block(words), **options)


# Normalização e citações


def test_normalization_ignores_case_and_punctuation_but_keeps_accents() -> None:
    assert clips.tokens_of("  Ninguém, ESPERAVA... o que?! ") == ["ninguém", "esperava", "o", "que"]
    assert clips.normalize_token("Fé") != clips.normalize_token("Fe")


def test_quote_is_found_with_different_punctuation_and_case() -> None:
    words = make_words()
    span = clips.find_quote(words, "o PASTOR, subiu ao púlpito!", 0, len(words))
    assert span is not None
    assert [w.text for w in words[span.first : span.last + 1]] == [
        "O",
        "pastor",
        "subiu",
        "ao",
        "púlpito",
    ]


def test_altered_quote_is_not_found() -> None:
    words = make_words()
    assert clips.find_quote(words, "O pastor subiu no púlpito", 0, len(words)) is None
    assert clips.find_quote(words, "", 0, len(words)) is None


def test_quote_outside_the_search_range_is_not_found() -> None:
    words = make_words()
    assert clips.find_quote(words, "Ninguém esperava o que", 20, len(words)) is None


def test_hyphenated_pronouns_match_however_whisper_split_them() -> None:
    # O Whisper costuma separar o pronome: "disse" e "-lhes".
    split = make_words(["E Deus disse -lhes: frutificai e matou -o ali."])
    joined = make_words(["E Deus disse-lhes: frutificai e matou-o ali."])
    for words in (split, joined):
        assert clips.find_quote(words, "Deus disse-lhes, Frutificai", 0, len(words)) is not None
        assert clips.find_quote(words, "e matou-o", 0, len(words)) is not None
        # Uma palavra trocada continua sem casar.
        assert clips.find_quote(words, "Deus disse-nos, Frutificai", 0, len(words)) is None


def test_dash_separates_words() -> None:
    words = make_words(["E abençoou -o e disse — Bem dito seja Abrão."])
    assert clips.find_quote(words, "e disse—Bem dito seja Abrão", 0, len(words)) is not None


# Localização


def test_paraphrased_start_discards_the_candidate() -> None:
    assert (
        evaluate(raw(start_quote="Ninguém imaginava o que houve ali"))
        is DiscardReason.QUOTE_NOT_FOUND
    )


def test_short_quote_is_refused() -> None:
    # Com menos de 5 palavras, a âncora poderia se repetir no episódio.
    assert evaluate(raw(end_quote="mudou o bairro")) is DiscardReason.QUOTE_TOO_SHORT


def test_end_before_the_start_is_refused() -> None:
    candidate = raw(
        start_quote="O pastor subiu ao púlpito",
        end_quote="Ninguém esperava o que aconteceu",
    )
    assert evaluate(candidate) is DiscardReason.QUOTE_NOT_FOUND


def test_quote_outside_the_block_is_refused() -> None:
    words = make_words()
    half = Block(0, words[0].start_ms, words[29].end_ms, 0, 30, "")
    assert clips.locate(raw(), words, half) is DiscardReason.QUOTE_NOT_FOUND


def test_located_span_runs_from_start_to_end() -> None:
    words = make_words()
    located = clips.locate(raw(), words, whole_block(words))
    assert not isinstance(located, DiscardReason)
    assert located.span.first == 0
    assert words[located.span.last].text == "bairro."


# Capítulos

CHAPTER_SENTENCES = [f"Frase número {n} sobre um assunto diferente aqui." for n in range(12)]


def chapter(title: str, quote: str) -> clips.RawChapter:
    return clips.RawChapter(title=title, quote=quote)


def test_chapters_are_verified_ordered_and_spaced() -> None:
    words = make_words(CHAPTER_SENTENCES)
    span = Span(0, len(words) - 1)
    found = clips.locate_chapters(
        [
            chapter("Começo", "Frase número 0 sobre um"),
            chapter("Perto demais", "Frase número 1 sobre um"),
            chapter("Inventado", "uma frase que ninguém disse"),
            chapter("Meio", "Frase número 6 sobre um"),
            chapter("Fora de ordem", "Frase número 3 sobre um"),
        ],
        words,
        span,
        words[0].start_ms,
    )
    assert [(item["title"], item["start_ms"]) for item in found] == [
        ("Começo", 0),
        ("Meio", 6 * 4200),
    ]


def test_first_chapter_always_starts_at_zero() -> None:
    words = make_words(CHAPTER_SENTENCES)
    span = Span(0, len(words) - 1)
    late = clips.locate_chapters(
        [chapter("Tarde", "Frase número 9 sobre um")], words, span, words[0].start_ms
    )
    assert late[0] == {"title": clips.OPENING_CHAPTER_TITLE, "start_ms": 0, "quote": ""}
    assert late[1]["start_ms"] == 9 * 4200
    near = clips.locate_chapters(
        [chapter("Logo", "Frase número 2 sobre um")], words, span, words[0].start_ms
    )
    assert near == [{"title": "Logo", "start_ms": 0, "quote": "Frase número 2 sobre um"}]


def test_evaluated_candidate_carries_its_chapters() -> None:
    result = evaluate(
        raw(chapters=[{"title": "A reação", "quote": "Então uma senhora levantou e"}])
    )
    assert [item["title"] for item in result.chapters] == ["A reação"]
    assert result.chapters[0]["start_ms"] == 0


# Fronteiras e tempos


def test_span_backtracks_to_the_start_of_the_sentence() -> None:
    words = make_words()
    middle = clips.find_quote(words, "subiu ao púlpito", 0, len(words))
    assert middle is not None
    adjusted = clips.adjust_span(words, Span(middle.first, middle.last))
    assert words[adjusted.first].text == "O"
    assert words[adjusted.last].text == "difícil."


def test_span_does_not_backtrack_into_a_long_sentence() -> None:
    long_sentence = [" ".join(f"palavra{n}" for n in range(40)) + "."]
    words = make_words(long_sentence)
    adjusted = clips.adjust_span(words, Span(35, 39))
    assert adjusted.first == 35


def test_times_come_from_the_words_with_padding() -> None:
    words = make_words()
    start, end = clips.span_times(words, Span(0, 10))
    assert start == 0
    assert end == words[10].end_ms + clips.PAD_END_MS
    # A folga nunca invade a palavra seguinte.
    _, tight_end = clips.span_times(words, Span(0, 9))
    assert tight_end == words[10].start_ms
    middle_start, _ = clips.span_times(words, Span(10, 19))
    assert words[9].end_ms <= middle_start <= words[10].start_ms


# Duração


def test_duration_limits_discard_short_and_long_cuts() -> None:
    assert evaluate(raw(), min_ms=80_000) is DiscardReason.TOO_SHORT
    assert evaluate(raw(), max_ms=20_000) is DiscardReason.TOO_LONG


# Score


def test_hybrid_score_uses_the_weights() -> None:
    dimensions = {
        "semantic": 100,
        "retention": 100,
        "completeness": 100,
        "linguistic": 0,
        "emotional": 0,
    }
    assert clips.hybrid_score(dimensions) == 70
    assert sum(clips.SCORE_WEIGHTS.values()) == pytest.approx(1.0)


def test_out_of_range_llm_scores_are_clamped() -> None:
    assert clips.llm_dimensions({"semantic": 150, "retention": -3, "emotional": "x"}) == {
        "semantic": 100,
        "retention": 0,
        "completeness": 0,
        "emotional": 0,
    }


def test_linguistic_score_penalizes_long_silences() -> None:
    fluent = make_words()
    slow = [Word(i * 3000, i * 3000 + 300, f"p{i}.", 0.9, f"p{i}") for i in range(20)]
    assert clips.linguistic_score(fluent, Span(0, 9)) > clips.linguistic_score(slow, Span(0, 19))


@pytest.mark.parametrize(
    ("score", "tier"),
    [
        (95, CandidateTier.EXCELLENT),
        (80, CandidateTier.VERY_GOOD),
        (79, CandidateTier.GOOD),
        (60, CandidateTier.ACCEPTABLE),
        (59, CandidateTier.BELOW_MINIMUM),
    ],
)
def test_tiers(score: int, tier: CandidateTier) -> None:
    assert clips.tier_for(score) is tier


def test_good_candidate_is_proposed() -> None:
    result = evaluate(raw())
    assert not isinstance(result, DiscardReason)
    assert result.status is CandidateStatus.PROPOSED
    assert result.discard_reason is None
    assert result.transcript_text.startswith("Ninguém esperava")
    assert result.breakdown["weights"] == clips.SCORE_WEIGHTS


def test_incomplete_and_low_score_are_kept_as_discarded() -> None:
    incomplete = evaluate(
        raw(scores={"semantic": 90, "retention": 90, "completeness": 40, "emotional": 90})
    )
    assert incomplete.status is CandidateStatus.DISCARDED
    assert incomplete.discard_reason is DiscardReason.INCOMPLETE
    weak = evaluate(
        raw(scores={"semantic": 20, "retention": 20, "completeness": 60, "emotional": 10})
    )
    assert weak.discard_reason is DiscardReason.LOW_SCORE


# Alegações


def test_fact_claims_become_unverified_and_invented_claims_are_dropped() -> None:
    result = evaluate(
        raw(
            claims=[
                {"text": "a igreja ia abrir as portas para todos", "kind": "FACT"},
                {"text": "a igreja tem mil membros", "kind": "FACT"},
                {"text": "a decisão mudou o bairro", "kind": "OPINION"},
            ]
        )
    )
    assert result.claims == [
        {
            "text": "a igreja ia abrir as portas para todos",
            "kind": "UNVERIFIED",
            "declared_as": "FACT",
        },
        {"text": "a decisão mudou o bairro", "kind": "OPINION"},
    ]
    assert result.notes["claims_dropped"] == 1


# Políticas


def test_flagged_category_requires_review_without_blocking() -> None:
    result = evaluate(raw(sensitivity=["GRAPHIC_VIOLENCE", "INVENTADA"]))
    assert result.status is CandidateStatus.PROPOSED
    assert result.policy.flags == ["GRAPHIC_VIOLENCE"]
    assert result.policy.requires_review


def test_blocked_category_blocks_even_a_great_candidate() -> None:
    result = evaluate(raw(sensitivity=["SEXUAL_CONTENT_MINORS"]))
    assert result.status is CandidateStatus.BLOCKED
    assert result.policy.blocked


def test_no_sensitivity_needs_no_review() -> None:
    outcome = clips.apply_policies([], RULES)
    assert outcome == clips.PolicyOutcome(flags=[], blocked=False, requires_review=False)


# Blocos


def test_blocks_cover_the_whole_transcript_with_overlap() -> None:
    sentences = [f"Frase número {n} com algumas palavras a mais aqui." for n in range(60)]
    segments = make_segments(sentences)
    blocks = clips.split_blocks(segments, target_ms=60_000, overlap_ms=10_000)
    assert len(blocks) > 2
    assert blocks[0].first_word == 0
    assert blocks[-1].end_word == sum(len(s.words) for s in segments)
    for previous, current in pairwise(blocks):
        assert current.first_word < previous.end_word
        assert current.first_word > previous.first_word
        assert previous.end_ms - previous.start_ms <= 60_000


def test_short_transcript_is_a_single_block() -> None:
    blocks = clips.split_blocks(make_segments())
    assert len(blocks) == 1
    assert "[00:00] Ninguém esperava" in blocks[0].text


def test_segments_without_words_are_ignored() -> None:
    empty = TranscriptSegmentData(start_ms=0, end_ms=10, text="", confidence=0.0, words=())
    assert clips.split_blocks([empty]) == []


# Duplicados


def test_overlapping_candidates_keep_the_best() -> None:
    first = evaluate(raw())
    second = evaluate(
        raw(scores={"semantic": 70, "retention": 70, "completeness": 70, "emotional": 70})
    )
    unique, duplicates = clips.deduplicate([second, first])
    assert duplicates == 1
    assert unique == [first]
