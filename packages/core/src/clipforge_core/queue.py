"""Aplicação Celery compartilhada: a API enfileira por nome, o worker registra as tarefas."""

from enum import StrEnum

from celery import Celery

from clipforge_core.config import get_settings

# O Redis reentrega tarefas não confirmadas ao fim do visibility_timeout. Ele precisa ser maior
# que a tarefa mais longa, senão ela roda duas vezes (ver docs/adr/0002-celery.md).
MAX_TASK_SECONDS = 4 * 3600
VISIBILITY_TIMEOUT_SECONDS = 5 * 3600

DEFAULT_SOFT_TIME_LIMIT_SECONDS = 600
DEFAULT_TIME_LIMIT_SECONDS = 660


class QueueName(StrEnum):
    DEFAULT = "default"
    MEDIA = "media"
    AI = "ai"
    PUBLISH = "publish"


def create_celery() -> Celery:
    redis_url = get_settings().redis_url.get_secret_value()
    app = Celery("clipforge", broker=redis_url, backend=redis_url)
    app.conf.update(
        task_default_queue=QueueName.DEFAULT.value,
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="UTC",
        enable_utc=True,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        # A mensagem será reentregue ao reconectar; continuar rodando duplicaria o trabalho.
        worker_cancel_long_running_tasks_on_connection_loss=True,
        task_track_started=True,
        task_soft_time_limit=DEFAULT_SOFT_TIME_LIMIT_SECONDS,
        task_time_limit=DEFAULT_TIME_LIMIT_SECONDS,
        result_expires=86400,
        worker_hijack_root_logger=False,
        broker_connection_retry_on_startup=True,
        broker_transport_options={
            "visibility_timeout": VISIBILITY_TIMEOUT_SECONDS,
            "queue_order_strategy": "priority",
            "priority_steps": list(range(10)),
            "sep": ":",
            "socket_connect_timeout": 3,
        },
        redis_socket_connect_timeout=3,
    )
    return app


celery_app = create_celery()
