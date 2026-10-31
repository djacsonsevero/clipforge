"""Limite de tentativas de login por conta. O limite por IP fica no Nginx."""

import hashlib
from typing import cast

import redis
import structlog

from clipforge_api.auth.service import normalize_email
from clipforge_api.checks import redis_client
from clipforge_api.config import get_api_settings

logger = structlog.get_logger(__name__)


def _key(email: str) -> str:
    digest = hashlib.sha256(normalize_email(email).encode()).hexdigest()
    return f"login_failures:{digest}"


def is_locked(email: str) -> bool:
    # Sem Redis o login continua funcionando: um bloqueio aqui trancaria todos fora do painel.
    try:
        count = cast("bytes | None", redis_client().get(_key(email)))
    except redis.RedisError as exc:
        logger.warning("login_throttle_unavailable", error=repr(exc))
        return False
    return count is not None and int(count) >= get_api_settings().login_max_failures


def register_failure(email: str) -> None:
    key = _key(email)
    try:
        with redis_client().pipeline() as pipe:
            pipe.incr(key)
            pipe.expire(key, get_api_settings().login_lockout_seconds)
            pipe.execute()
    except redis.RedisError as exc:
        logger.warning("login_throttle_unavailable", error=repr(exc))


def reset(email: str) -> None:
    try:
        redis_client().delete(_key(email))
    except redis.RedisError as exc:
        logger.warning("login_throttle_unavailable", error=repr(exc))
