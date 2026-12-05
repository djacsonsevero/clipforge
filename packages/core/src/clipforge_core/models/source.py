import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from clipforge_core.db.base import Base, TimestampMixin


class Source(TimestampMixin, Base):
    """O status de autorização não fica aqui: vem sempre da permissão mais recente."""

    __tablename__ = "sources"
    __table_args__ = (
        CheckConstraint(
            "poll_interval_minutes BETWEEN 15 AND 10080", name="poll_interval_minutes_range"
        ),
        Index(
            "uq_sources_active_url",
            "url",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(2048))
    platform: Mapped[str] = mapped_column(String(40))
    channel_name: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40))
    language: Mapped[str] = mapped_column(String(16))
    poll_interval_minutes: Mapped[int] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    # Canal de destino dos cortes desta fonte. Vazio, vale o perfil padrão.
    channel_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("channel_profiles.id", ondelete="SET NULL")
    )


class SourcePermission(Base):
    """Somente inserção: mudar uma permissão é gravar outra linha. Vale a de maior id."""

    __tablename__ = "source_permissions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'AUTHORIZED', 'REJECTED', 'EXPIRED', 'UNKNOWN')",
            name="status_valid",
        ),
        CheckConstraint(
            "license_type IN ('OWN_CONTENT', 'EXPLICIT_PERMISSION', 'PUBLIC_DOMAIN', 'CC0', "
            "'CC_BY', 'CC_BY_SA', 'CC_BY_NC', 'CC_BY_NC_SA', 'CC_BY_ND', 'CC_BY_NC_ND', "
            "'STANDARD_COPYRIGHT', 'UNKNOWN')",
            name="license_type_valid",
        ),
        CheckConstraint(
            "valid_until IS NULL OR valid_from IS NULL OR valid_until > valid_from",
            name="validity_order",
        ),
        CheckConstraint(
            "status <> 'AUTHORIZED' OR "
            "(permission_reference IS NOT NULL AND "
            "license_type NOT IN ('UNKNOWN', 'STANDARD_COPYRIGHT'))",
            name="authorized_has_basis",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="RESTRICT"), index=True
    )
    status: Mapped[str] = mapped_column(String(20))
    license_type: Mapped[str] = mapped_column(String(40))
    permission_reference: Mapped[str | None] = mapped_column(Text)
    granted_by: Mapped[str | None] = mapped_column(String(200))
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    allows_commercial_use: Mapped[bool] = mapped_column(Boolean, server_default=false())
    allows_derivatives: Mapped[bool] = mapped_column(Boolean, server_default=false())
    requires_attribution: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    share_alike_accepted: Mapped[bool] = mapped_column(Boolean, server_default=false())
    notes: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
