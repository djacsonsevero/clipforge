from enum import StrEnum

from fastapi import APIRouter
from pydantic import BaseModel

from clipforge_api import checks
from clipforge_api.checks import ComponentStatus
from clipforge_api.dependencies import Authenticated
from clipforge_core import __version__

router = APIRouter()


class OverallStatus(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"


class SystemStatus(BaseModel):
    status: OverallStatus
    version: str
    api: ComponentStatus
    database: ComponentStatus
    migrations: ComponentStatus
    redis: ComponentStatus
    worker: ComponentStatus
    scheduler: ComponentStatus


@router.get("/status")
def system_status(_: Authenticated) -> SystemStatus:
    """Estado de cada componente, para o painel. Só informa up ou down."""
    database = checks.check_database()
    migrations = (
        checks.check_migrations() if database is ComponentStatus.UP else ComponentStatus.DOWN
    )
    redis = checks.check_redis()
    # Sem broker, o ping do Celery só gastaria tempo tentando reconectar.
    worker = checks.check_worker() if redis is ComponentStatus.UP else ComponentStatus.DOWN
    scheduler = checks.check_scheduler() if redis is ComponentStatus.UP else ComponentStatus.DOWN
    components = (database, migrations, redis, worker, scheduler)
    overall = (
        OverallStatus.OK
        if all(item is ComponentStatus.UP for item in components)
        else OverallStatus.DEGRADED
    )
    return SystemStatus(
        status=overall,
        version=__version__,
        api=ComponentStatus.UP,
        database=database,
        migrations=migrations,
        redis=redis,
        worker=worker,
        scheduler=scheduler,
    )
