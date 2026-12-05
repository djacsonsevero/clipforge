"""Pré-score de relevância, só com metadados.

Qualidade do áudio, presença de fala e densidade de informação dependem do arquivo e entram no
score final, depois da transcrição (docs/01-analise-de-requisitos.md, A6). O score só ordena a
fila: não rejeita nada, e nenhum tema é penalizado.

A demanda vem do radar de outliers (domain/audience.py) e só existe depois que o canal tem vídeos
maduros o bastante para comparar. Fator desconhecido sai da conta e os pesos dos demais são
redistribuídos, para um vídeo novo ou de acervo não ser punido por falta de dado.
"""

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from clipforge_core.domain.enums import SourceCategory

WEIGHTS = {"theme": 0.30, "demand": 0.30, "duration": 0.20, "novelty": 0.10, "interest": 0.10}
PENDING_FACTORS = ("audio_quality", "speech_presence", "information_density")

THEME_TERMS = frozenset(
    """
    alcorao anjo anjos apocalipse apostolo arqueologia ateismo ateu biblia bible budismo buddhism
    cabala catolica catolico catholic christian christianity conspiracao conspiracy crista
    cristianismo cristao cristo demonio deus divino espirita espiritismo espiritual
    espiritualidade evangelho faith faraos filosofia god gospel heresia hinduismo igreja
    illuminati inquisicao islam islamismo jesus judaismo judaism maconaria messias mistica
    misterio misterios mystery philosophy profecia profeta prophecy religiao religioes religion
    sagrado santo seita spiritual spirituality teologia templarios templo theology vaticano
    """.split()
)
INTEREST_TERMS = frozenset(
    """
    debate entrevista interview podcast revelacao revelado segredo segredos secret oculto
    escondido verdade truth historia history origem proibido controverso polemica descoberta
    """.split()
)

THEME_BASE_KNOWN_CATEGORY = 30
THEME_POINTS_TITLE = 15
THEME_POINTS_TEXT = 5
INTEREST_BASE = 40
INTEREST_POINTS_QUESTION = 20
INTEREST_POINTS_TERM = 15
NOVELTY_HALF_LIFE_DAYS = 180
NOVELTY_FLOOR = 10

# No Redis, 0 é a prioridade mais alta da fila e 9 a mais baixa.
DEFAULT_QUEUE_PRIORITY = 5


@dataclass(frozen=True)
class RelevanceInput:
    title: str
    description: str
    tags: tuple[str, ...]
    category: SourceCategory
    duration_seconds: int | None
    published_at: datetime | None


@dataclass(frozen=True)
class RelevanceResult:
    score: int
    breakdown: dict[str, Any]


def _tokens(text: str) -> set[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return set(re.findall(r"[a-z0-9]+", plain))


def _theme(data: RelevanceInput) -> int:
    base = THEME_BASE_KNOWN_CATEGORY if data.category is not SourceCategory.OTHER else 0
    title_hits = _tokens(data.title) & THEME_TERMS
    text_hits = (_tokens(data.description) | _tokens(" ".join(data.tags))) & THEME_TERMS
    score = (
        base
        + len(title_hits) * THEME_POINTS_TITLE
        + len(text_hits - title_hits) * THEME_POINTS_TEXT
    )
    return min(score, 100)


def _interest(data: RelevanceInput) -> int:
    question = INTEREST_POINTS_QUESTION if "?" in data.title else 0
    hits = _tokens(data.title) & INTEREST_TERMS
    return min(INTEREST_BASE + question + len(hits) * INTEREST_POINTS_TERM, 100)


def _novelty(published_at: datetime | None, now: datetime) -> int:
    if published_at is None:
        return NOVELTY_FLOOR
    age_days = max((now - published_at).total_seconds() / 86400, 0)
    remaining: float = 0.5 ** (age_days / NOVELTY_HALF_LIFE_DAYS)
    return max(round(100 * remaining), NOVELTY_FLOOR)


def _duration(seconds: int | None) -> int:
    """Episódios de 45 min a 3 h rendem vários cortes de 12 a 35 min (docs/adr/0010).

    Abaixo de 20 min quase não há o que cortar; acima de 5 h, a análise fica cara e a escuta
    cansativa.
    """
    if not seconds:
        return 0
    for limit, score in ((1200, 10), (2700, 60), (10800, 100), (18000, 80)):
        if seconds <= limit:
            return score
    return 40


def combine(factors: Mapping[str, Any]) -> int:
    """Média ponderada só dos fatores conhecidos."""
    known = {name: float(factors[name]) for name in WEIGHTS if factors.get(name) is not None}
    total_weight = sum(WEIGHTS[name] for name in known)
    if not total_weight:
        return 0
    return round(sum(WEIGHTS[name] * value for name, value in known.items()) / total_weight)


def pre_score(data: RelevanceInput, *, now: datetime, demand: int | None = None) -> RelevanceResult:
    factors: dict[str, int | None] = {
        "theme": _theme(data),
        "demand": demand,
        "duration": _duration(data.duration_seconds),
        "novelty": _novelty(data.published_at, now),
        "interest": _interest(data),
    }
    return RelevanceResult(
        score=combine(factors),
        breakdown={"stage": "metadata", **factors, "pending": list(PENDING_FACTORS)},
    )


def with_demand(breakdown: Mapping[str, Any], demand: int | None) -> RelevanceResult:
    """Recalcula o total quando a demanda muda, sem precisar dos metadados originais."""
    updated = {**breakdown, "demand": demand}
    return RelevanceResult(score=combine(updated), breakdown=updated)


def queue_priority(score: int | None) -> int:
    """Vídeos mais relevantes passam à frente na fila de mídia, que atende um job por vez."""
    if score is None:
        return DEFAULT_QUEUE_PRIORITY
    return 9 - min(max(score, 0), 99) // 10
