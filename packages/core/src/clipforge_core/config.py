"""Configuração da aplicação, lida do ambiente."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "console"] = "json"

    database_url: SecretStr
    redis_url: SecretStr
    media_root: Path = Path("/data/media")
    # Identidades visuais dos canais (assets/brand), copiadas para a imagem do worker.
    brand_assets_root: Path = Path("/app/assets/brand")

    # Só o worker recebe a chave; a API lê apenas os limites para exibi-los.
    youtube_api_key: SecretStr | None = None
    # A política do YouTube permite no máximo 30 dias sem atualizar (docs/01, restrição E2).
    youtube_metadata_max_age_days: int = Field(default=30, ge=6, le=30)
    # Abaixo das 10.000 unidades diárias, para sobrar cota para a publicação (Fase 11).
    youtube_quota_discovery_budget: int = Field(default=8000, ge=1, le=10000)
    discovery_max_videos_per_poll: int = Field(default=200, ge=1, le=5000)
    # Cota diária total do projeto no Google; a publicação usa o que a descoberta não usou.
    youtube_quota_daily_limit: int = Field(default=10000, ge=1)

    # Publicação no YouTube (docs/adr/0016). Sem estas variáveis, a conexão do canal fica
    # desligada e o painel avisa.
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: SecretStr | None = None
    google_oauth_redirect_uri: str | None = None
    # Chave Fernet que cifra os tokens de renovação do YouTube guardados no banco.
    token_encryption_key: SecretStr | None = None
    # Categoria dos vídeos no YouTube: 22 é "Pessoas e blogs".
    youtube_category_id: str = "22"
    publish_timezone: str = "America/Sao_Paulo"

    # Abaixo deste espaço livre, novos arquivos são recusados.
    storage_min_free_gb: int = Field(default=20, ge=0)
    # O Nginx aceita até 50 GB; este é o limite efetivo.
    upload_max_gb: int = Field(default=20, ge=1, le=50)
    whisper_model: str = "medium"
    whisper_device: Literal["cpu", "cuda", "auto"] = "cpu"
    whisper_compute_type: str = "int8"

    # Seleção de cortes por IA (docs/adr/0009). Só o worker recebe a chave.
    llm_provider: Literal["anthropic"] = "anthropic"
    anthropic_api_key: SecretStr | None = None
    llm_model: str = "claude-opus-5-5"
    # Triagem de vídeos longuíssimos: escolhe quais janelas o modelo principal analisa.
    llm_model_cheap: str = "claude-haiku-5-5"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    # Cortes longos, horizontais, de 12 a 35 minutos (docs/adr/0010).
    clip_min_seconds: int = Field(default=720, ge=5, le=7200)
    clip_max_seconds: int = Field(default=2100, ge=10, le=10800)
    clip_min_score: int = Field(default=60, ge=0, le=100)
    # Janelas de 2 horas analisadas por vídeo; acima disso, a triagem escolhe as melhores.
    analysis_max_blocks: int = Field(default=4, ge=1, le=100)
    # Só episódios ou vídeos completos: abaixo disto, o vídeo de origem é recusado.
    source_min_duration_minutes: int = Field(default=30, ge=0, le=600)
    cost_limit_daily_usd: float = Field(default=5.0, ge=0)
    cost_limit_monthly_usd: float = Field(default=50.0, ge=0)

    @field_validator(
        "youtube_api_key",
        "anthropic_api_key",
        "google_oauth_client_id",
        "google_oauth_client_secret",
        "google_oauth_redirect_uri",
        "token_encryption_key",
        mode="before",
    )
    @classmethod
    def _empty_key_is_absent(cls, value: object) -> object:
        return value or None

    @model_validator(mode="after")
    def _clip_range_is_valid(self) -> "Settings":
        if self.clip_min_seconds >= self.clip_max_seconds:
            raise ValueError("CLIP_MIN_SECONDS precisa ser menor que CLIP_MAX_SECONDS.")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
