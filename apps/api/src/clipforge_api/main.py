from fastapi import FastAPI

from clipforge_api.middleware import RequestContextMiddleware
from clipforge_api.routers import health, system
from clipforge_core import __version__
from clipforge_core.config import get_settings
from clipforge_core.logging import configure_logging


def create_app() -> FastAPI:
    configure_logging()
    docs_enabled = get_settings().app_env != "production"

    app = FastAPI(
        title="ClipForge API",
        version=__version__,
        docs_url="/api/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs_enabled else None,
    )
    app.add_middleware(RequestContextMiddleware)
    app.include_router(health.router, prefix="/api/health", tags=["health"])
    app.include_router(system.router, prefix="/api/v1/system", tags=["system"])
    return app


app = create_app()
