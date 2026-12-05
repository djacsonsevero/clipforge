"""Gasto com IA: orçamento conferido antes de cada chamada, cache e registro (docs/adr/0009)."""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from clipforge_core.config import get_settings
from clipforge_core.domain.enums import LlmCallStatus
from clipforge_core.domain.llm import BudgetExceededError, LLMProvider, LLMRequest
from clipforge_core.models import LlmCall

DAILY_LIMIT_MESSAGE = "O limite diário de gasto com IA foi atingido."
MONTHLY_LIMIT_MESSAGE = "O limite mensal de gasto com IA foi atingido."


@dataclass(frozen=True)
class Spend:
    today_usd: Decimal
    month_usd: Decimal
    daily_limit_usd: Decimal
    monthly_limit_usd: Decimal
    calls_today: int

    @property
    def exhausted_reason(self) -> str | None:
        if self.today_usd >= self.daily_limit_usd:
            return DAILY_LIMIT_MESSAGE
        if self.month_usd >= self.monthly_limit_usd:
            return MONTHLY_LIMIT_MESSAGE
        return None


def _day_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def current_spend(session: Session, *, now: datetime | None = None) -> Spend:
    """Dia e mês em UTC, como a cobrança do fornecedor."""
    moment = now or datetime.now(UTC)
    day = _day_start(moment)
    month = day.replace(day=1)
    today, calls = session.execute(
        select(func.coalesce(func.sum(LlmCall.cost_usd), 0), func.count()).where(
            LlmCall.created_at >= day
        )
    ).one()
    month_total = session.scalar(
        select(func.coalesce(func.sum(LlmCall.cost_usd), 0)).where(LlmCall.created_at >= month)
    )
    settings = get_settings()
    return Spend(
        today_usd=Decimal(today),
        month_usd=Decimal(month_total or 0),
        daily_limit_usd=Decimal(str(settings.cost_limit_daily_usd)),
        monthly_limit_usd=Decimal(str(settings.cost_limit_monthly_usd)),
        calls_today=int(calls),
    )


def ensure_budget(session: Session, *, now: datetime | None = None) -> None:
    reason = current_spend(session, now=now).exhausted_reason
    if reason:
        raise BudgetExceededError(reason)


def prompt_hash(request: LLMRequest) -> str:
    """Mesmo modelo, esforço, instruções, conteúdo e schema dão a mesma resposta útil."""
    payload = json.dumps(
        {
            "model": request.model,
            "effort": request.effort,
            "system": request.system,
            "user": request.user,
            "schema": request.schema,
            "max_tokens": request.max_tokens,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def cached_call(session: Session, digest: str) -> LlmCall | None:
    return session.scalar(
        select(LlmCall)
        .where(
            LlmCall.prompt_hash == digest,
            LlmCall.status == LlmCallStatus.SUCCEEDED.value,
            LlmCall.response.is_not(None),
        )
        .order_by(LlmCall.id.desc())
        .limit(1)
    )


@dataclass(frozen=True)
class CallOutcome:
    call: LlmCall
    cache_hit: bool


def call_llm(
    session: Session,
    provider: LLMProvider,
    request: LLMRequest,
    *,
    job_id: uuid.UUID | None,
    now: datetime | None = None,
) -> CallOutcome:
    """Grava e confirma cada chamada na hora: o gasto não some se o job falhar depois.

    O orçamento é conferido antes da chamada; uma única chamada pode passar um pouco do
    limite, nunca duas.
    """
    digest = prompt_hash(request)
    cached = cached_call(session, digest)
    if cached is not None:
        return CallOutcome(call=cached, cache_hit=True)
    ensure_budget(session, now=now)
    response = provider.complete(request)
    call = LlmCall(
        provider=response.provider,
        model=response.model or request.model,
        purpose=request.purpose,
        prompt_hash=digest,
        status=response.status.value,
        input_tokens=response.input_tokens,
        output_tokens=response.output_tokens,
        cache_read_tokens=response.cache_read_tokens,
        cache_write_tokens=response.cache_write_tokens,
        cost_usd=response.cost_usd,
        response=response.data,
        job_id=job_id,
    )
    session.add(call)
    session.commit()
    return CallOutcome(call=call, cache_hit=False)
