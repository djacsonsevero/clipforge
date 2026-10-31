from clipforge_core.queue import (
    DEFAULT_TIME_LIMIT_SECONDS,
    MAX_TASK_SECONDS,
    VISIBILITY_TIMEOUT_SECONDS,
    celery_app,
)


def test_visibility_timeout_exceeds_longest_task() -> None:
    """Se falhar, tarefas longas passam a rodar duas vezes (docs/adr/0002-celery.md)."""
    assert VISIBILITY_TIMEOUT_SECONDS > MAX_TASK_SECONDS
    assert (
        celery_app.conf.broker_transport_options["visibility_timeout"] == VISIBILITY_TIMEOUT_SECONDS
    )
    assert DEFAULT_TIME_LIMIT_SECONDS <= MAX_TASK_SECONDS


def test_tasks_survive_worker_loss() -> None:
    assert celery_app.conf.task_acks_late is True
    assert celery_app.conf.task_reject_on_worker_lost is True
    assert celery_app.conf.worker_prefetch_multiplier == 1
    assert celery_app.conf.worker_cancel_long_running_tasks_on_connection_loss is True


def test_only_json_is_accepted() -> None:
    """Pickle permitiria execução de código a partir de uma mensagem na fila."""
    assert celery_app.conf.accept_content == ["json"]
