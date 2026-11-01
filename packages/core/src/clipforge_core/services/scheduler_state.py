"""Sinal de vida do agendador, gravado a cada ciclo do despacho."""

import json
from dataclasses import dataclass
from functools import lru_cache

import redis

from clipforge_core.config import get_settings

HEARTBEAT_KEY = "clipforge:scheduler:heartbeat"
# Bem acima do ciclo de 60 s, para um atraso pontual não acusar queda.
HEARTBEAT_TTL_SECONDS = 300


@dataclass(frozen=True)
class SchedulerTick:
    youtube_key_configured: bool


@lru_cache
def _client() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url.get_secret_value(),
        socket_connect_timeout=2,
        socket_timeout=2,
    )


def record_tick(*, youtube_key_configured: bool) -> None:
    payload = json.dumps({"youtube_key_configured": youtube_key_configured})
    _client().set(HEARTBEAT_KEY, payload, ex=HEARTBEAT_TTL_SECONDS)


def read_tick() -> SchedulerTick | None:
    raw = _client().get(HEARTBEAT_KEY)
    if raw is None:
        return None
    return SchedulerTick(youtube_key_configured=json.loads(raw)["youtube_key_configured"])  # type: ignore[arg-type]
