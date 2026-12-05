"""Só episódios completos dos canais originais viram cortes (docs/adr/0010)."""

import pytest

from clipforge_core.domain.origin import (
    OriginReason,
    check_origin,
    looks_like_cut_channel,
    looks_like_cut_video,
)


@pytest.mark.parametrize(
    "name",
    [
        "Cortes do Flow [OFICIAL]",
        "https://www.youtube.com/@cortesdoflow",
        "https://www.youtube.com/@flowcortes",
        "PodcastClips",
        "Inteligência Ltda. Highlights",
        "Melhores Momentos do Podcast",
        "CORTES PODPAH",
    ],
)
def test_cut_channels_are_recognized(name: str) -> None:
    assert looks_like_cut_channel(name)


@pytest.mark.parametrize(
    "name",
    [
        "Flow Podcast",
        "https://www.youtube.com/@flowpodcast",
        "Eclipse Podcast",
        "Corte Real Podcast",
        "Inteligência Ltda.",
        None,
        "",
    ],
)
def test_original_channels_pass(name: str | None) -> None:
    assert not looks_like_cut_channel(name)


@pytest.mark.parametrize(
    "title",
    [
        "FULANO EXPLICA TUDO - CORTE",
        "Fulano (Corte)",
        "[CORTES] a melhor resposta",
        "CORTE: o que ninguém conta",
        "Cortes do Podpah: melhor momento",
        "Melhores momentos do episódio",
        "A resposta #shorts",
        "A resposta #cortes",
    ],
)
def test_cut_videos_are_recognized(title: str) -> None:
    assert looks_like_cut_video(title)


@pytest.mark.parametrize(
    "title",
    [
        "O corte de gastos do governo | Podcast #120",
        "Corte de cabelo masculino",
        "Episódio completo #45 com Fulano",
        None,
    ],
)
def test_full_episodes_pass(title: str | None) -> None:
    assert not looks_like_cut_video(title)


def test_check_origin_reasons() -> None:
    def check(**fields: object) -> OriginReason | None:
        base: dict[str, object] = {
            "title": "Episódio 10",
            "channel_title": "Flow Podcast",
            "duration_seconds": 7200,
            "min_duration_seconds": 1800,
        }
        base.update(fields)
        return check_origin(**base)  # type: ignore[arg-type]

    assert check() is None
    assert check(channel_title="Cortes do Flow") is OriginReason.CUT_CHANNEL
    assert check(title="Episódio 10 - Corte") is OriginReason.CUT_VIDEO
    assert check(duration_seconds=900) is OriginReason.NOT_FULL_EPISODE
    # Duração desconhecida é conferida de novo quando o arquivo chega.
    assert check(duration_seconds=None) is None
