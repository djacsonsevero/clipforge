from datetime import date, datetime

from sqlalchemy import Date, DateTime, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from clipforge_core.db.base import Base


class ApiQuotaUsage(Base):
    """Gasto do dia, contado no dia do fornecedor. O do YouTube vira à meia-noite do Pacífico."""

    __tablename__ = "api_quota_usage"

    provider: Mapped[str] = mapped_column(String(40), primary_key=True)
    usage_date: Mapped[date] = mapped_column(Date, primary_key=True)
    units: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    calls: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    exhausted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
