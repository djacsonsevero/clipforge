from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from clipforge_api.auth.service import ensure_initial_admin
from clipforge_api.middleware import RequestContextMiddleware
from clipforge_api.routers import (
    ai,
    audit,
    auth,
    channel_profiles,
    clips,
    discovery,
    health,
    jobs,
    media,
    sources,
    system,
    users,
    youtube,
)
from clipforge_core import __version__
from clipforge_core.config import get_settings
from clipforge_core.logging import configure_logging
from clipforge_core.services.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    ServiceError,
)

ERROR_STATUS: dict[type[ServiceError], int] = {
    NotFoundError: status.HTTP_404_NOT_FOUND,
    ConflictError: status.HTTP_409_CONFLICT,
    InvalidInputError: status.HTTP_422_UNPROCESSABLE_CONTENT,
}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await run_in_threadpool(ensure_initial_admin)
    yield


def create_app() -> FastAPI:
    configure_logging()
    docs_enabled = get_settings().app_env != "production"

    app = FastAPI(
        title="ClipForge API",
        version=__version__,
        docs_url="/api/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
    )
    app.add_middleware(RequestContextMiddleware)

    @app.exception_handler(ServiceError)
    async def handle_service_error(_: Request, exc: ServiceError) -> JSONResponse:
        return JSONResponse({"detail": exc.message}, status_code=ERROR_STATUS[type(exc)])

    app.include_router(health.router, prefix="/api/health", tags=["health"])
    app.include_router(auth.router, prefix="/api/v1/auth", tags=["auth"])
    app.include_router(users.router, prefix="/api/v1/users", tags=["users"])
    app.include_router(sources.router, prefix="/api/v1/sources", tags=["sources"])
    app.include_router(discovery.router, prefix="/api/v1/discovery", tags=["discovery"])
    app.include_router(media.router, prefix="/api/v1/discovery", tags=["media"])
    app.include_router(ai.router, prefix="/api/v1", tags=["ai"])
    app.include_router(clips.router, prefix="/api/v1", tags=["clips"])
    app.include_router(youtube.router, prefix="/api/v1", tags=["youtube"])
    app.include_router(
        channel_profiles.router, prefix="/api/v1/channel-profiles", tags=["channel-profiles"]
    )
    app.include_router(jobs.router, prefix="/api/v1/jobs", tags=["jobs"])
    app.include_router(audit.router, prefix="/api/v1/audit", tags=["audit"])
    app.include_router(system.router, prefix="/api/v1/system", tags=["system"])
    return app


app = create_app()
