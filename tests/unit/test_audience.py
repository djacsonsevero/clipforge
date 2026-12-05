"""Radar de outliers, demanda no pré-score e prioridade na fila de mídia."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from clipforge_core.domain.audience import (
    BASELINE_WINDOW,
    MATURITY_DAYS,
    AudienceSample,
    demand_score,
    outlier_ratios,
)
from clipforge_core.domain.enums import SourceCategory
from clipforge_core.domain.relevance import (
    DEFAULT_QUEUE_PRIORITY,
    RelevanceInput,
    combine,
    pre_score,
    queue_priority,
    with_demand,
)
from clipforge_core.services import jobs

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
OLD = NOW - timedelta(days=60)


def sample(video_id: str, views: int | None, published_at: datetime | None = OLD) -> AudienceSample:
    return AudienceSample(video_id=video_id, view_count=views, published_at=published_at)


def channel(*views: int) -> list[AudienceSample]:
    return [sample(f"v{index}", count) for index, count in enumerate(views)]


# Radar de outliers


def test_ratio_is_views_over_the_channel_median() -> None:
    ratios = outlier_ratios([*channel(100, 100, 100, 100, 100), sample("viral", 1000)], now=NOW)
    assert ratios["viral"] == 10.0
    assert ratios["v0"] == 1.0


def test_small_channel_has_no_comparison() -> None:
    ratios = outlier_ratios(channel(100, 200, 300, 400), now=NOW)
    assert set(ratios.values()) == {None}


def test_recent_video_is_not_compared_nor_counted_in_the_baseline() -> None:
    young = NOW - timedelta(days=MATURITY_DAYS - 1)
    ratios = outlier_ratios([*channel(100, 100, 100, 100), sample("novo", 5000, young)], now=NOW)
    # Só quatro vídeos maduros: ainda não há base, nem para o novo nem para os demais.
    assert set(ratios.values()) == {None}


def test_video_without_public_count_is_left_out() -> None:
    ratios = outlier_ratios([*channel(100, 100, 100, 100, 100), sample("oculto", None)], now=NOW)
    assert ratios["oculto"] is None
    assert ratios["v0"] == 1.0


def test_same_video_in_two_sources_counts_once() -> None:
    # Contado duas vezes, o viral levaria a mediana de 100 para 550.
    samples = [*channel(100, 100, 100, 1000, 1000), sample("v4", 1000)]
    assert outlier_ratios(samples, now=NOW)["v4"] == 10.0


def test_baseline_uses_only_the_most_recent_videos() -> None:
    recent = [
        sample(f"r{index}", 1000, OLD + timedelta(hours=index)) for index in range(BASELINE_WINDOW)
    ]
    ancient = [sample(f"a{index}", 10, OLD - timedelta(days=900 + index)) for index in range(80)]
    ratios = outlier_ratios([*recent, *ancient], now=NOW)
    assert ratios["r0"] == 1.0
    assert ratios["a0"] == 0.01


def test_channel_with_zero_views_has_no_comparison() -> None:
    assert set(outlier_ratios(channel(0, 0, 0, 0, 0), now=NOW).values()) == {None}


@pytest.mark.parametrize(
    ("ratio", "expected"),
    [(1.0, 50), (10.0, 100), (100.0, 100), (0.1, 0), (0.0, 0), (2.0, 65), (0.5, 35)],
)
def test_demand_is_logarithmic_and_bounded(ratio: float, expected: int) -> None:
    assert demand_score(ratio) == expected


# Demanda no pré-score


def data() -> RelevanceInput:
    return RelevanceInput(
        title="Um vídeo",
        description="",
        tags=(),
        category=SourceCategory.RELIGION,
        duration_seconds=1800,
        published_at=NOW,
    )


def test_unknown_demand_is_left_out_of_the_weighted_average() -> None:
    factors = {"theme": 80, "demand": None, "duration": 80, "novelty": 80, "interest": 80}
    assert combine(factors) == 80


def test_old_breakdown_without_demand_still_scores() -> None:
    assert combine({"theme": 60, "duration": 60, "novelty": 60, "interest": 60}) == 60


def test_pre_score_records_demand_even_when_unknown() -> None:
    result = pre_score(data(), now=NOW)
    assert result.breakdown["demand"] is None
    assert 0 <= result.score <= 100


def test_demand_moves_the_score_both_ways() -> None:
    base = pre_score(data(), now=NOW)
    high = with_demand(base.breakdown, 100)
    low = with_demand(base.breakdown, 0)
    assert low.score < base.score < high.score
    assert high.breakdown["demand"] == 100
    # Os demais fatores não mudam.
    assert high.breakdown["theme"] == base.breakdown["theme"]


def test_removing_demand_returns_to_the_original_score() -> None:
    base = pre_score(data(), now=NOW)
    assert with_demand(with_demand(base.breakdown, 100).breakdown, None).score == base.score


# Prioridade na fila de mídia


@pytest.mark.parametrize(
    ("score", "priority"),
    [(None, DEFAULT_QUEUE_PRIORITY), (100, 0), (95, 0), (90, 0), (89, 1), (55, 4), (0, 9)],
)
def test_more_relevant_videos_get_a_higher_priority(score: int | None, priority: int) -> None:
    # No Redis, 0 é a prioridade mais alta.
    assert queue_priority(score) == priority


def test_enqueue_sends_the_job_priority(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, Any]] = []
    monkeypatch.setattr(
        jobs.celery_app, "send_task", lambda name, **options: sent.append({"name": name, **options})
    )
    job: Any = SimpleNamespace(id="abc", job_type="media.transcribe", queue="media", priority=2)
    jobs.enqueue(job)
    assert sent == [{"name": "media.transcribe", "args": ["abc"], "queue": "media", "priority": 2}]
