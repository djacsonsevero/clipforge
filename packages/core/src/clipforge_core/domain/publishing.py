"""Regras da publicação no YouTube: corpo do vídeo, agendamento e cota (docs/adr/0016)."""

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

# Cota: o envio de vídeo tem balde próprio (100 por dia); capa e legenda saem das 10.000 unidades.
UPLOADS_PER_DAY = 100
THUMBNAIL_UNITS = 50
CAPTION_UNITS = 400
# Agendar com folga: o YouTube recusa horário no passado e o processamento leva minutos.
MIN_SCHEDULE_LEAD = timedelta(minutes=15)
MAX_SCHEDULE_AHEAD = timedelta(days=180)


class Privacy(StrEnum):
    PUBLIC = "public"
    UNLISTED = "unlisted"
    PRIVATE = "private"


class PublicationStatus(StrEnum):
    QUEUED = "QUEUED"
    UPLOADING = "UPLOADING"
    WAITING_QUOTA = "WAITING_QUOTA"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"


class ScheduleError(ValueError):
    pass


def check_schedule(publish_at: datetime | None, *, now: datetime) -> None:
    if publish_at is None:
        return
    if publish_at.tzinfo is None:
        raise ScheduleError("Informe o horário com fuso.")
    if publish_at < now + MIN_SCHEDULE_LEAD:
        raise ScheduleError("Agende com pelo menos 15 minutos de antecedência.")
    if publish_at > now + MAX_SCHEDULE_AHEAD:
        raise ScheduleError("Agende para no máximo 180 dias à frente.")


def video_resource(
    *,
    title: str,
    description: str,
    category_id: str,
    language: str,
    privacy: Privacy,
    publish_at: datetime | None,
    contains_synthetic_media: bool,
) -> dict[str, Any]:
    """O recurso enviado no início do envio. Agendado, o vídeo sobe privado até o horário."""
    status: dict[str, Any] = {
        "privacyStatus": Privacy.PRIVATE.value if publish_at else privacy.value,
        "selfDeclaredMadeForKids": False,
        "containsSyntheticMedia": contains_synthetic_media,
    }
    if publish_at is not None:
        status["publishAt"] = publish_at.isoformat().replace("+00:00", "Z")
    return {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": category_id,
            "defaultLanguage": language,
            "defaultAudioLanguage": language,
        },
        "status": status,
    }
