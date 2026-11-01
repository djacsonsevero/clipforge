import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from clipforge_core.db.base import Base, TimestampMixin


class SourceVideo(TimestampMixin, Base):
    """Um vídeo descoberto em uma fonte.

    As colunas de permissão registram a decisão da última avaliação. Para decidir um uso, chame
    sempre `check_video_usage`, que recalcula a partir da permissão atual da fonte.
    """

    __tablename__ = "source_videos"
    __table_args__ = (
        UniqueConstraint("source_id", "source_video_id"),
        CheckConstraint(
            "processing_status IN ('DISCOVERED', 'AUTHORIZED', 'AWAITING_ASSET', 'DOWNLOADING', "
            "'DOWNLOADED', 'TRANSCRIBING', 'TRANSCRIBED', 'ANALYZING', 'CANDIDATES_FOUND', "
            "'REJECTED', 'FAILED')",
            name="processing_status_valid",
        ),
        CheckConstraint(
            "relevance_score IS NULL OR relevance_score BETWEEN 0 AND 100",
            name="relevance_score_range",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id", ondelete="RESTRICT"))
    source_video_id: Mapped[str] = mapped_column(String(64))
    source_url: Mapped[str] = mapped_column(String(2048))
    source_channel: Mapped[str | None] = mapped_column(Text)
    source_channel_id: Mapped[str | None] = mapped_column(String(64))
    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    platform_license: Mapped[str | None] = mapped_column(String(40))
    licensed_content: Mapped[bool] = mapped_column(Boolean, server_default=false())
    permission_status: Mapped[str] = mapped_column(String(20))
    license_type: Mapped[str] = mapped_column(String(40))
    permission_reference: Mapped[str | None] = mapped_column(Text)
    permission_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("source_permissions.id", ondelete="RESTRICT")
    )
    processing_status: Mapped[str] = mapped_column(String(30), index=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(40))
    relevance_score: Mapped[int | None] = mapped_column(Integer)
    relevance_breakdown: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    metadata_refreshed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    metadata_purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unavailable_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
