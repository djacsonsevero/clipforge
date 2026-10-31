from fastapi import APIRouter, Response, status
from pydantic import BaseModel

from clipforge_api import checks
from clipforge_api.checks import ComponentStatus

router = APIRouter()


class LiveResponse(BaseModel):
    status: str = "ok"


class ReadyResponse(BaseModel):
    ready: bool
    database: ComponentStatus
    migrations: ComponentStatus
    redis: ComponentStatus


@router.get("/live")
def live() -> LiveResponse:
    """O processo está de pé. Não consulta dependências."""
    return LiveResponse()


@router.get("/ready", responses={503: {"model": ReadyResponse}})
def ready(response: Response) -> ReadyResponse:
    """A API consegue atender: banco acessível, schema atualizado e Redis acessível."""
    database = checks.check_database()
    migrations = (
        checks.check_migrations() if database is ComponentStatus.UP else ComponentStatus.DOWN
    )
    redis = checks.check_redis()
    is_ready = all(item is ComponentStatus.UP for item in (database, migrations, redis))
    if not is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return ReadyResponse(ready=is_ready, database=database, migrations=migrations, redis=redis)
