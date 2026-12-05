"""Canais do YouTube conectados e publicações dos cortes (docs/adr/0016)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, String, Text, false, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from clipforge_core.db.base import Base, TimestampMixin


class YouTubeChannel(TimestampMixin, Base):
    """Um canal autorizado por OAuth. O token de renovação só existe cifrado."""

    __tablename__ = "youtube_channels"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    channel_external_id: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(Text)
    encrypted_refresh_token: Mapped[str] = mapped_column(Text)
    scopes: Mapped[list[str]] = mapped_column(JSONB)
    authorized_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Um canal do YouTube por perfil: é para ele que os cortes do perfil são publicados.
    channel_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("channel_profiles.id", ondelete="SET NULL"), unique=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=true())
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )


class YouTubePublication(TimestampMixin, Base):
    """O envio de um corte aprovado. `upload_key` impede enviar o mesmo corte duas vezes."""

    __tablename__ = "youtube_publications"
    __table_args__ = (
        CheckConstraint(
            "status IN ('QUEUED', 'UPLOADING', 'WAITING_QUOTA', 'PUBLISHED', 'FAILED')",
            name="status_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    clip_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("clips.id", ondelete="CASCADE"), unique=True
    )
    youtube_channel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("youtube_channels.id", ondelete="RESTRICT"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), index=True)
    upload_key: Mapped[str] = mapped_column(String(100), unique=True)
    # Sessão do envio retomável: se a conexão cair, o envio continua de onde parou.
    upload_session_uri: Mapped[str | None] = mapped_column(Text)
    youtube_video_id: Mapped[str | None] = mapped_column(String(32), unique=True)
    privacy_status: Mapped[str | None] = mapped_column(String(20))
    publish_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    thumbnail_set: Mapped[bool] = mapped_column(Boolean, server_default=false())
    captions_set: Mapped[bool] = mapped_column(Boolean, server_default=false())
    # Cópia da permissão no momento do envio: o rastro legal fica mesmo se ela mudar depois.
    permission_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
