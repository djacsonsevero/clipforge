"""Tarefas de diagnóstico do próprio worker."""

import socket
import subprocess
import tempfile

from sqlalchemy import text

from clipforge_core.config import get_settings
from clipforge_core.db.session import get_engine
from clipforge_core.queue import celery_app


def ffmpeg_version() -> str:
    output = subprocess.run(
        ["ffmpeg", "-version"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    ).stdout
    return output.splitlines()[0]


def check_database() -> None:
    with get_engine().connect() as connection:
        connection.execute(text("SELECT 1"))


def check_media_storage() -> None:
    with tempfile.NamedTemporaryFile(dir=get_settings().media_root):
        pass


@celery_app.task(name="system.ping", soft_time_limit=30, time_limit=40)
def ping() -> dict[str, str]:
    """Confirma as dependências do worker; qualquer falha faz a tarefa falhar."""
    check_database()
    check_media_storage()
    return {"hostname": socket.gethostname(), "ffmpeg": ffmpeg_version()}
