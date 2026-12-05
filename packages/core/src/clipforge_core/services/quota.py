"""Cota diária de APIs externas, gravada no banco para valer entre processos."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from clipforge_core.config import get_settings
from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.catalog import QuotaExhaustedError
from clipforge_core.models import ApiQuotaUsage

YOUTUBE_PROVIDER = "youtube"
# O envio de vídeos tem cota própria no Google, contada à parte (docs/adr/0016).
YOUTUBE_UPLOADS_PROVIDER = "youtube_uploads"
YOUTUBE_QUOTA_TIMEZONE = ZoneInfo("America/Los_Angeles")

EXHAUSTED_MESSAGE = "A cota diária do YouTube para a descoberta acabou; ela volta à meia-noite PT."


@dataclass(frozen=True)
class QuotaStatus:
    day: date
    units: int
    calls: int
    budget: int
    exhausted: bool


def youtube_quota_day(now: datetime) -> date:
    return now.astimezone(YOUTUBE_QUOTA_TIMEZONE).date()


def reserve_units(
    session: Session,
    *,
    units: int,
    budget: int,
    now: datetime,
    provider: str = YOUTUBE_PROVIDER,
) -> bool:
    """Soma de forma atômica: dois workers juntos não conseguem ultrapassar o orçamento."""
    table = ApiQuotaUsage.__table__
    statement = insert(ApiQuotaUsage).values(
        provider=provider, usage_date=youtube_quota_day(now), units=units, calls=1
    )
    upsert = statement.on_conflict_do_update(
        index_elements=["provider", "usage_date"],
        set_={"units": table.c.units + units, "calls": table.c.calls + 1, "updated_at": now},
        where=(table.c.units + units <= budget) & table.c.exhausted_at.is_(None),
    ).returning(table.c.units)
    return session.execute(upsert).first() is not None


def mark_exhausted(session: Session, *, now: datetime) -> None:
    statement = insert(ApiQuotaUsage).values(
        provider=YOUTUBE_PROVIDER, usage_date=youtube_quota_day(now), exhausted_at=now
    )
    session.execute(
        statement.on_conflict_do_update(
            index_elements=["provider", "usage_date"],
            set_={"exhausted_at": now, "updated_at": now},
        )
    )


def quota_status(session: Session, *, now: datetime) -> QuotaStatus:
    day = youtube_quota_day(now)
    budget = get_settings().youtube_quota_discovery_budget
    row = session.get(ApiQuotaUsage, (YOUTUBE_PROVIDER, day), populate_existing=True)
    units = row.units if row else 0
    return QuotaStatus(
        day=day,
        units=units,
        calls=row.calls if row else 0,
        budget=budget,
        exhausted=units >= budget or (row is not None and row.exhausted_at is not None),
    )


class DbQuotaGuard:
    """Usa transação própria: o gasto continua contado mesmo se o job falhar depois."""

    def reserve(self, units: int) -> None:
        budget = get_settings().youtube_quota_discovery_budget
        with get_session_factory()() as session, session.begin():
            allowed = reserve_units(session, units=units, budget=budget, now=datetime.now(UTC))
        if not allowed:
            raise QuotaExhaustedError(EXHAUSTED_MESSAGE)

    def mark_exhausted(self) -> None:
        with get_session_factory()() as session, session.begin():
            mark_exhausted(session, now=datetime.now(UTC))
