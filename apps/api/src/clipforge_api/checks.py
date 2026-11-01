"""Verificações de dependências. Falhas vão para o log, nunca para a resposta HTTP."""

from collections.abc import Callable
from enum import StrEnum
from functools import lru_cache

import redis
import structlog
from sqlalchemy import text

from clipforge_core.config import get_settings
from clipforge_core.db.migration_state import is_schema_current
from clipforge_core.db.session import get_engine
from clipforge_core.queue import celery_app
from clipforge_core.services.scheduler_state import SchedulerTick, read_tick

logger = structlog.get_logger(__name__)


class ComponentStatus(StrEnum):
    UP = "up"
    DOWN = "down"


@lru_cache
def redis_client() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url.get_secret_value(),
        socket_connect_timeout=2,
        socket_timeout=2,
    )


def _ping_database() -> bool:
    with get_engine().connect() as connection:
        connection.execute(text("SELECT 1"))
    return True


def _schema_is_current() -> bool:
    with get_engine().connect() as connection:
        return is_schema_current(connection)


def _ping_redis() -> bool:
    return bool(redis_client().ping())


def _ping_worker() -> bool:
    return bool(celery_app.control.ping(timeout=1.0))


def _scheduler_is_ticking() -> bool:
    return read_tick() is not None


def read_scheduler_tick() -> SchedulerTick | None:
    """Sem Redis não há como saber: o painel mostra o agendador como fora do ar."""
    try:
        return read_tick()
    except Exception as exc:
        logger.warning("dependency_check_failed", component="scheduler", error=repr(exc))
        return None


def _run(name: str, check: Callable[[], bool]) -> ComponentStatus:
    try:
        return ComponentStatus.UP if check() else ComponentStatus.DOWN
    except Exception as exc:
        logger.warning("dependency_check_failed", component=name, error=repr(exc))
        return ComponentStatus.DOWN


def check_database() -> ComponentStatus:
    return _run("database", _ping_database)


def check_migrations() -> ComponentStatus:
    return _run("migrations", _schema_is_current)


def check_redis() -> ComponentStatus:
    return _run("redis", _ping_redis)


def check_worker() -> ComponentStatus:
    return _run("worker", _ping_worker)


def check_scheduler() -> ComponentStatus:
    return _run("scheduler", _scheduler_is_ticking)
