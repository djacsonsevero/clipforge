"""Configuração exclusiva da API: o worker não recebe estes segredos."""

from functools import lru_cache

from pydantic import Field, SecretStr

from clipforge_core.config import Settings


class ApiSettings(Settings):
    session_ttl_hours: int = Field(default=12, ge=1, le=720)
    login_max_failures: int = Field(default=5, ge=1)
    login_lockout_seconds: int = Field(default=900, ge=1)
    admin_email: str | None = None
    admin_initial_password: SecretStr | None = None

    @property
    def cookie_secure(self) -> bool:
        return self.app_env == "production"


@lru_cache
def get_api_settings() -> ApiSettings:
    return ApiSettings()  # type: ignore[call-arg]
