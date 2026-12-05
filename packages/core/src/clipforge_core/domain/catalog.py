"""Interface de um catálogo de vídeos: só metadados, nunca o arquivo (docs/adr/0004)."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from clipforge_core.domain.enums import PlatformLicense


@dataclass(frozen=True)
class VideoFacts:
    video_id: str
    url: str
    title: str
    description: str
    tags: tuple[str, ...]
    channel_id: str | None
    channel_title: str | None
    published_at: datetime | None
    duration_seconds: int | None
    platform_license: PlatformLicense | None
    licensed_content: bool
    # Transmissão ao vivo ou agendada: ainda não há duração nem gravação final.
    is_live: bool = False
    # Contagem pública; None quando o canal a esconde.
    view_count: int | None = None


class CatalogError(Exception):
    """A mensagem aparece no painel: nunca inclua chaves, URLs com segredo ou respostas cruas."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class CatalogTransientError(CatalogError):
    """Rede, 5xx ou limite de taxa: vale tentar de novo."""


class CatalogPermanentError(CatalogError):
    """URL não suportada, canal inexistente ou chave recusada: repetir não adianta."""


class MediaFileError(CatalogPermanentError):
    """Arquivo inválido, sem áudio ou sem espaço para processar."""


class QuotaExhaustedError(CatalogError):
    """Não repete: a cota só volta à meia-noite do Pacífico."""


class QuotaGuard(Protocol):
    def reserve(self, units: int) -> None:
        """Registra o gasto antes da chamada ou levanta QuotaExhaustedError."""

    def mark_exhausted(self) -> None:
        """O fornecedor informou que a cota acabou: para de chamar até a renovação."""


class VideoCatalog(Protocol):
    def iter_video_id_pages(self, source_url: str) -> Iterator[list[str]]:
        """Páginas de IDs da fonte, dos mais recentes para os mais antigos."""

    def get_videos(self, video_ids: list[str]) -> list[VideoFacts]:
        """Metadados atuais. Um vídeo removido ou privado simplesmente não aparece."""
