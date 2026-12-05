"""Seleção de cortes: blocos, conferência das citações, fronteiras e score (docs/adr/0009).

O modelo de linguagem só sugere. Quem decide é este módulo, que trata a resposta como texto não
confiável: hook, setup e payoff precisam existir literalmente na transcrição, os tempos saem das
palavras transcritas e nunca da resposta, e só cortes contíguos são aceitos (docs/01, A8 e A9).
"""

import re
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from itertools import pairwise
from typing import Any

from clipforge_core.domain.enums import (
    CandidateStatus,
    CandidateTier,
    ClaimKind,
    MomentType,
    PolicyAction,
)
from clipforge_core.domain.transcript import TranscriptSegmentData

BLOCK_TARGET_MS = 6 * 60_000
BLOCK_OVERLAP_MS = 60_000
MIN_QUOTE_TOKENS = 3
# Recua até este limite para começar no início da frase; avança até o outro para terminá-la.
MAX_BACKTRACK_MS = 10_000
MAX_EXTEND_MS = 5_000
SENTENCE_PAUSE_MS = 700
PAD_START_MS = 150
PAD_END_MS = 300
LONG_PAUSE_MS = 1_000
MIN_COMPLETENESS = 50
# Dois candidatos que dividem mais que isto do menor deles são o mesmo momento.
MAX_OVERLAP = 0.5

SCORE_WEIGHTS = {
    "semantic": 0.25,
    "retention": 0.25,
    "completeness": 0.20,
    "linguistic": 0.15,
    "emotional": 0.15,
}
LLM_DIMENSIONS = ("semantic", "retention", "completeness", "emotional")
TIERS = (
    (90, CandidateTier.EXCELLENT),
    (80, CandidateTier.VERY_GOOD),
    (70, CandidateTier.GOOD),
    (60, CandidateTier.ACCEPTABLE),
)

SENTENCE_END = re.compile(r"[.!?…][\"'”»)\]]*$")
NON_WORD = re.compile(r"[^\w]+")
WORD_PART = re.compile(r"\w+")


class DiscardReason(StrEnum):
    QUOTE_NOT_FOUND = "QUOTE_NOT_FOUND"
    QUOTE_TOO_SHORT = "QUOTE_TOO_SHORT"
    TOO_SHORT = "TOO_SHORT"
    TOO_LONG = "TOO_LONG"
    INCOMPLETE = "INCOMPLETE"
    LOW_SCORE = "LOW_SCORE"
    DUPLICATE = "DUPLICATE"


# Palavras e blocos


@dataclass(frozen=True)
class Word:
    start_ms: int
    end_ms: int
    text: str
    confidence: float
    token: str


def normalize_token(text: str) -> str:
    """Caixa, pontuação e espaços não contam; acentos e letras contam."""
    return NON_WORD.sub("", text.casefold())


def tokens_of(text: str) -> list[str]:
    """Hífen e travessão separam palavras, como o espaço.

    O Whisper transcreve pronomes ligados por hífen como palavras à parte ("disse" e "-lhes"),
    e o modelo de linguagem os cita juntos ("disse-lhes"). Quebrar nos dois lados faz a mesma
    fala casar, sem aceitar nenhuma palavra trocada.
    """
    return WORD_PART.findall(text.casefold())


def flatten_words(segments: Sequence[TranscriptSegmentData]) -> list[Word]:
    return [
        Word(word.start_ms, word.end_ms, word.text, word.confidence, normalize_token(word.text))
        for segment in segments
        for word in segment.words
    ]


@dataclass(frozen=True)
class Block:
    index: int
    start_ms: int
    end_ms: int
    # Faixa de palavras [first_word, end_word) no vetor de flatten_words.
    first_word: int
    end_word: int
    text: str


def _clock(ms: int) -> str:
    seconds = ms // 1000
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


def split_blocks(
    segments: Sequence[TranscriptSegmentData],
    *,
    target_ms: int = BLOCK_TARGET_MS,
    overlap_ms: int = BLOCK_OVERLAP_MS,
) -> list[Block]:
    """Janelas de alguns minutos que terminam em fim de segmento e se sobrepõem.

    A sobreposição evita perder um momento que atravessa a divisa entre dois blocos.
    """
    usable = [segment for segment in segments if segment.words]
    offsets = [0]
    for segment in usable:
        offsets.append(offsets[-1] + len(segment.words))

    blocks: list[Block] = []
    first = 0
    while first < len(usable):
        last = first
        while (
            last + 1 < len(usable) and usable[last + 1].end_ms - usable[first].start_ms <= target_ms
        ):
            last += 1
        part = usable[first : last + 1]
        blocks.append(
            Block(
                index=len(blocks),
                start_ms=part[0].start_ms,
                end_ms=part[-1].end_ms,
                first_word=offsets[first],
                end_word=offsets[last + 1],
                text="\n".join(
                    f"[{_clock(segment.start_ms)}] {segment.text.strip()}" for segment in part
                ),
            )
        )
        if last + 1 >= len(usable):
            break
        resume = last + 1
        while resume - 1 > first and usable[resume - 1].start_ms >= part[-1].end_ms - overlap_ms:
            resume -= 1
        first = max(resume, first + 1)
    return blocks


# Conferência das citações


@dataclass(frozen=True)
class Span:
    # Índices das palavras, inclusivos.
    first: int
    last: int


def find_quote(words: Sequence[Word], quote: str, start: int, end: int) -> Span | None:
    """Primeira ocorrência literal da citação entre as palavras [start, end)."""
    needle = tokens_of(quote)
    if not needle:
        return None
    # Uma palavra transcrita pode virar mais de um token; cada token lembra a palavra de origem.
    positions: list[int] = []
    tokens: list[str] = []
    for index in range(start, end):
        for token in tokens_of(words[index].text):
            positions.append(index)
            tokens.append(token)
    size = len(needle)
    for offset in range(len(tokens) - size + 1):
        if tokens[offset : offset + size] == needle:
            return Span(positions[offset], positions[offset + size - 1])
    return None


@dataclass(frozen=True)
class RawCandidate:
    """O que o modelo devolveu, ainda sem nenhuma garantia."""

    moment_type: str
    hook: str
    setup: str
    development: str
    payoff: str
    reason: str
    scores: Mapping[str, Any]
    suggested_title: str
    claims: Sequence[Mapping[str, Any]]
    sensitivity: Sequence[str]

    @classmethod
    def from_response(cls, item: Mapping[str, Any]) -> "RawCandidate":
        return cls(
            moment_type=str(item.get("moment_type", MomentType.OTHER.value)),
            hook=str(item.get("hook", "")),
            setup=str(item.get("setup", "")),
            development=str(item.get("development", "")),
            payoff=str(item.get("payoff", "")),
            reason=str(item.get("reason", "")),
            scores=dict(item.get("scores") or {}),
            suggested_title=str(item.get("suggested_title", "")),
            claims=list(item.get("claims") or []),
            sensitivity=[str(value) for value in item.get("sensitivity") or []],
        )


@dataclass(frozen=True)
class Located:
    span: Span
    hook: Span
    payoff: Span


def locate(raw: RawCandidate, words: Sequence[Word], block: Block) -> Located | DiscardReason:
    """Hook, setup, desenvolvimento e payoff na ordem da fala, todos dentro do bloco."""
    for quote in (raw.hook, raw.setup, raw.payoff):
        if len(tokens_of(quote)) < MIN_QUOTE_TOKENS:
            return DiscardReason.QUOTE_TOO_SHORT
    hook = find_quote(words, raw.hook, block.first_word, block.end_word)
    if hook is None:
        return DiscardReason.QUOTE_NOT_FOUND
    setup = find_quote(words, raw.setup, hook.first, block.end_word)
    if setup is None:
        return DiscardReason.QUOTE_NOT_FOUND
    anchor = setup
    if tokens_of(raw.development):
        development = find_quote(words, raw.development, setup.first, block.end_word)
        if development is None:
            return DiscardReason.QUOTE_NOT_FOUND
        anchor = development
    payoff = find_quote(words, raw.payoff, anchor.first, block.end_word)
    if payoff is None:
        return DiscardReason.QUOTE_NOT_FOUND
    last = max(payoff.last, anchor.last, setup.last, hook.last)
    return Located(span=Span(hook.first, last), hook=hook, payoff=payoff)


# Fronteiras


def _ends_sentence(word: Word) -> bool:
    return bool(SENTENCE_END.search(word.text.strip()))


def adjust_span(words: Sequence[Word], span: Span) -> Span:
    """Começa no início da frase e termina no fim dela, sem ir longe demais."""
    first = span.first
    while first > 0:
        previous, current = words[first - 1], words[first]
        if _ends_sentence(previous) or current.start_ms - previous.end_ms >= SENTENCE_PAUSE_MS:
            break
        if words[span.first].start_ms - previous.start_ms > MAX_BACKTRACK_MS:
            # Frase longa demais para recuar: fica onde o modelo indicou.
            first = span.first
            break
        first -= 1

    last = span.last
    while last + 1 < len(words) and not _ends_sentence(words[last]):
        following = words[last + 1]
        if following.start_ms - words[last].end_ms >= SENTENCE_PAUSE_MS:
            break
        if following.end_ms - words[span.last].end_ms > MAX_EXTEND_MS:
            last = span.last
            break
        last += 1
    return Span(first, last)


def span_times(words: Sequence[Word], span: Span) -> tuple[int, int]:
    """Uma pequena folga nas pontas, sem invadir a palavra vizinha."""
    first, last = words[span.first], words[span.last]
    start = first.start_ms - PAD_START_MS
    if span.first > 0:
        start = max(start, words[span.first - 1].end_ms)
    end = last.end_ms + PAD_END_MS
    if span.last + 1 < len(words):
        end = min(end, words[span.last + 1].start_ms)
    return max(0, min(start, first.start_ms)), max(end, last.end_ms)


def span_text(words: Sequence[Word], span: Span) -> str:
    return " ".join(" ".join(word.text.split()) for word in words[span.first : span.last + 1])


# Score


def _clamp(value: float, low: float = 0, high: float = 100) -> float:
    return max(low, min(high, value))


def _trapezoid(
    value: float, zero_low: float, full_low: float, full_high: float, zero_high: float
) -> float:
    if full_low <= value <= full_high:
        return 100.0
    if value < full_low:
        return _clamp((value - zero_low) / (full_low - zero_low) * 100)
    return _clamp((zero_high - value) / (zero_high - full_high) * 100)


def linguistic_score(words: Sequence[Word], span: Span) -> int:
    """Calculado das palavras: ritmo de fala, confiança da transcrição e pausas longas."""
    part = words[span.first : span.last + 1]
    duration_ms = max(part[-1].end_ms - part[0].start_ms, 1)
    rate = len(part) / (duration_ms / 1000)
    rate_score = _trapezoid(rate, 1.0, 2.2, 3.5, 5.0)
    confidence = statistics.fmean(word.confidence for word in part)
    confidence_score = _clamp((confidence - 0.6) / (0.95 - 0.6) * 100)
    silence = sum(
        max(0, current.start_ms - previous.end_ms)
        for previous, current in pairwise(part)
        if current.start_ms - previous.end_ms >= LONG_PAUSE_MS
    )
    pause_score = _clamp(100 - silence / duration_ms / 0.25 * 100)
    return round((rate_score + confidence_score + pause_score) / 3)


def llm_dimensions(scores: Mapping[str, Any]) -> dict[str, int]:
    """O modelo tende a ser otimista; valores fora da escala ou ausentes viram limites."""
    result: dict[str, int] = {}
    for name in LLM_DIMENSIONS:
        try:
            value = float(scores.get(name, 0))
        except (TypeError, ValueError):
            value = 0.0
        result[name] = round(_clamp(value))
    return result


def hybrid_score(dimensions: Mapping[str, int]) -> int:
    return round(sum(SCORE_WEIGHTS[name] * dimensions[name] for name in SCORE_WEIGHTS))


def tier_for(score: int) -> CandidateTier:
    for minimum, tier in TIERS:
        if score >= minimum:
            return tier
    return CandidateTier.BELOW_MINIMUM


# Alegações e política de conteúdo


def validate_claims(
    raw_claims: Sequence[Mapping[str, Any]], words: Sequence[Word], span: Span
) -> tuple[list[dict[str, str]], int]:
    """Só fica a alegação que está no trecho, palavra por palavra.

    Sem fonte registrada, nada é apresentado como fato: FACT vira UNVERIFIED (docs/01, A10).
    """
    kept: list[dict[str, str]] = []
    dropped = 0
    for claim in raw_claims:
        text = str(claim.get("text", ""))
        try:
            kind = ClaimKind(str(claim.get("kind", "")))
        except ValueError:
            kind = ClaimKind.UNVERIFIED
        if find_quote(words, text, span.first, span.last + 1) is None:
            dropped += 1
            continue
        item = {"text": text, "kind": kind.value}
        if kind is ClaimKind.FACT:
            item["kind"] = ClaimKind.UNVERIFIED.value
            item["declared_as"] = ClaimKind.FACT.value
        kept.append(item)
    return kept, dropped


@dataclass(frozen=True)
class PolicyRule:
    action: PolicyAction
    is_hard_block: bool = False


@dataclass(frozen=True)
class PolicyOutcome:
    flags: list[str]
    blocked: bool
    requires_review: bool


def apply_policies(categories: Sequence[str], rules: Mapping[str, PolicyRule]) -> PolicyOutcome:
    flags = sorted({category for category in categories if category in rules})
    actions = {rules[flag].action for flag in flags}
    blocked = PolicyAction.BLOCK in actions
    return PolicyOutcome(
        flags=flags,
        blocked=blocked,
        requires_review=blocked or PolicyAction.FLAG in actions,
    )


# Candidato final


@dataclass
class Evaluated:
    raw: RawCandidate
    span: Span
    start_ms: int
    end_ms: int
    transcript_text: str
    score: int
    breakdown: dict[str, Any]
    tier: CandidateTier
    status: CandidateStatus
    discard_reason: DiscardReason | None
    claims: list[dict[str, str]]
    policy: PolicyOutcome
    block_index: int
    notes: dict[str, int] = field(default_factory=dict)

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


def evaluate(
    raw: RawCandidate,
    words: Sequence[Word],
    block: Block,
    *,
    min_ms: int,
    max_ms: int,
    min_score: int,
    rules: Mapping[str, PolicyRule],
) -> Evaluated | DiscardReason:
    """Confere, ajusta e pontua. Citação que não confere não vira candidato, nem descartado."""
    located = locate(raw, words, block)
    if isinstance(located, DiscardReason):
        return located
    span = adjust_span(words, located.span)
    start_ms, end_ms = span_times(words, span)
    duration = end_ms - start_ms
    if duration < min_ms:
        return DiscardReason.TOO_SHORT
    if duration > max_ms:
        return DiscardReason.TOO_LONG

    dimensions = {**llm_dimensions(raw.scores), "linguistic": linguistic_score(words, span)}
    score = hybrid_score(dimensions)
    claims, dropped_claims = validate_claims(raw.claims, words, span)
    policy = apply_policies(raw.sensitivity, rules)

    discard: DiscardReason | None = None
    if dimensions["completeness"] < MIN_COMPLETENESS:
        discard = DiscardReason.INCOMPLETE
    elif score < min_score:
        discard = DiscardReason.LOW_SCORE
    if policy.blocked:
        status = CandidateStatus.BLOCKED
    elif discard is not None:
        status = CandidateStatus.DISCARDED
    else:
        status = CandidateStatus.PROPOSED

    return Evaluated(
        raw=raw,
        span=span,
        start_ms=start_ms,
        end_ms=end_ms,
        transcript_text=span_text(words, span),
        score=score,
        breakdown={**dimensions, "weights": SCORE_WEIGHTS},
        tier=tier_for(score),
        status=status,
        discard_reason=discard,
        claims=claims,
        policy=policy,
        block_index=block.index,
        notes={"claims_dropped": dropped_claims},
    )


def _overlap(first: Evaluated, second: Evaluated) -> float:
    shared = min(first.end_ms, second.end_ms) - max(first.start_ms, second.start_ms)
    return max(shared, 0) / min(first.duration_ms, second.duration_ms)


def deduplicate(candidates: Sequence[Evaluated]) -> tuple[list[Evaluated], int]:
    """Blocos se sobrepõem, e o mesmo momento pode vir duas vezes: fica o de maior score."""
    kept: list[Evaluated] = []
    duplicates = 0
    for candidate in sorted(candidates, key=lambda item: (-item.score, item.start_ms)):
        if any(_overlap(candidate, other) > MAX_OVERLAP for other in kept):
            duplicates += 1
            continue
        kept.append(candidate)
    return sorted(kept, key=lambda item: item.start_ms), duplicates
