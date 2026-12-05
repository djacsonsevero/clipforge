"""Radar de outliers: quanto um vídeo rendeu acima ou abaixo do normal do próprio canal.

O número de views sozinho não diz nada: 50 mil é pouco num canal grande e muito num pequeno. Por
isso cada vídeo é comparado à mediana do canal. Só entram vídeos com pelo menos MATURITY_DAYS de
publicação, porque a maior parte das views chega nas primeiras semanas e um vídeo novo ainda não
pode ser comparado a um antigo. É o mesmo critério das ferramentas de "outliers" para criadores,
e usa só a contagem pública que a API já devolve na consulta de metadados (docs/adr/0008).

O sinal mede o interesse do público pelo tema e pelo gancho. Ele serve para ordenar o que pedir
ao parceiro e o que transcrever primeiro; não autoriza nada e não rejeita nada.
"""

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

MATURITY_DAYS = 14
# Menos que isso e a mediana muda demais com um único vídeo.
MIN_BASELINE_VIDEOS = 5
# Só os mais recentes: o público de um canal muda com o tempo.
BASELINE_WINDOW = 50


@dataclass(frozen=True)
class AudienceSample:
    # Identificador na plataforma: o mesmo vídeo em duas fontes conta uma vez só.
    video_id: str
    view_count: int | None
    published_at: datetime | None


def is_mature(sample: AudienceSample, now: datetime) -> bool:
    return (
        sample.view_count is not None
        and sample.published_at is not None
        and now - sample.published_at >= timedelta(days=MATURITY_DAYS)
    )


def outlier_ratios(samples: Sequence[AudienceSample], *, now: datetime) -> dict[str, float | None]:
    """Views do vídeo divididas pela mediana do canal. None quando ainda não dá para comparar."""
    mature: dict[str, AudienceSample] = {}
    for sample in samples:
        if is_mature(sample, now):
            mature.setdefault(sample.video_id, sample)
    recent = sorted(
        mature.values(),
        key=lambda item: item.published_at or now,
        reverse=True,
    )[:BASELINE_WINDOW]

    ratios: dict[str, float | None] = {sample.video_id: None for sample in samples}
    if len(recent) < MIN_BASELINE_VIDEOS:
        return ratios
    median = statistics.median(item.view_count or 0 for item in recent)
    if median <= 0:
        return ratios
    for video_id, sample in mature.items():
        ratios[video_id] = round((sample.view_count or 0) / median, 2)
    return ratios


def demand_score(ratio: float) -> int:
    """Escala logarítmica: a mediana vale 50, dez vezes a mediana vale 100, um décimo vale 0.

    O log impede que um único viral de 100 vezes a mediana esmague todos os outros vídeos da fila.
    """
    if ratio <= 0:
        return 0
    return max(0, min(100, round(50 + 50 * math.log10(ratio))))
