"""Ponto de entrada do worker e do agendador: `celery -A clipforge_worker.app worker|beat`."""

from typing import Any

from celery import signals

from clipforge_core.logging import configure_logging
from clipforge_core.queue import celery_app

DISPATCH_TASK = "discovery.dispatch"
DISPATCH_INTERVAL_SECONDS = 60

celery_app.conf.include = [
    "clipforge_worker.tasks.system",
    "clipforge_worker.tasks.discovery",
    "clipforge_worker.tasks.media",
    "clipforge_worker.tasks.ai",
    "clipforge_worker.tasks.editing",
    "clipforge_worker.tasks.publishing",
]

# Um único ciclo decide tudo a partir do banco. Assim, nada se perde se o agendador ou a máquina
# ficarem desligados: o que venceu nesse período é executado no ciclo seguinte.
celery_app.conf.beat_schedule = {
    "dispatch": {
        "task": DISPATCH_TASK,
        "schedule": DISPATCH_INTERVAL_SECONDS,
        # Sem worker, os ciclos não se acumulam na fila.
        "options": {"expires": DISPATCH_INTERVAL_SECONDS - 5},
    },
}


@signals.setup_logging.connect
def _setup_logging(**_: Any) -> None:
    configure_logging()


@signals.beat_init.connect
def _dispatch_on_start(**_: Any) -> None:
    """Sem isto, o primeiro ciclo só viria depois de um intervalo inteiro."""
    celery_app.send_task(DISPATCH_TASK, expires=DISPATCH_INTERVAL_SECONDS)


app = celery_app
