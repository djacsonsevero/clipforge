"""Configuração da aplicação, lida do ambiente."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    database_url: SecretStr
    redis_url: SecretStr
    media_root: Path = Path("/data/media")


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
