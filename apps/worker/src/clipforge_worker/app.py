"""Ponto de entrada do worker: `celery -A clipforge_worker.app worker`."""

from typing import Any

from celery import signals

from clipforge_core.logging import configure_logging
from clipforge_core.queue import celery_app

celery_app.conf.include = ["clipforge_worker.tasks.system"]


@signals.setup_logging.connect
def _setup_logging(**_: Any) -> None:
    configure_logging()


app = celery_app
