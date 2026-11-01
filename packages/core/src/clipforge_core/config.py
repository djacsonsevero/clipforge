"""Configuração da aplicação, lida do ambiente."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    database_url: SecretStr
    redis_url: SecretStr
    media_root: Path = Path("/data/media")

    # Só o worker recebe a chave; a API lê apenas os limites para exibi-los.
    youtube_api_key: SecretStr | None = None
    # A política do YouTube permite no máximo 30 dias sem atualizar (docs/01, restrição E2).
    youtube_metadata_max_age_days: int = Field(default=30, ge=6, le=30)
    # Abaixo das 10.000 unidades diárias, para sobrar cota para a publicação (Fase 11).
    youtube_quota_discovery_budget: int = Field(default=8000, ge=1, le=10000)
    discovery_max_videos_per_poll: int = Field(default=200, ge=1, le=5000)

    # Abaixo deste espaço livre, novos arquivos são recusados.
    storage_min_free_gb: int = Field(default=20, ge=0)
    # O Nginx aceita até 50 GB; este é o limite efetivo.
    upload_max_gb: int = Field(default=20, ge=1, le=50)
    whisper_model: str = "medium"
    whisper_device: Literal["cpu", "cuda", "auto"] = "cpu"
    whisper_compute_type: str = "int8"

    @field_validator("youtube_api_key", mode="before")
    @classmethod
    def _empty_key_is_absent(cls, value: object) -> object:
        return value or None


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
