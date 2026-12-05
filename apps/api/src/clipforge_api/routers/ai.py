"""Seleção de cortes por IA: candidatos, nova análise e gasto (docs/adr/0009)."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict

from clipforge_api.dependencies import AdminWriter, Authenticated, DbSession, client_ip
from clipforge_core.config import get_settings
from clipforge_core.domain.enums import CandidateStatus, CandidateTier, MomentType
from clipforge_core.services import ai_usage, clip_selection, jobs

router = APIRouter()


class CandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    start_ms: int
    end_ms: int
    moment_type: MomentType
    # Cortes longos: hook é a citação de abertura e payoff a de fechamento (docs/adr/0010).
    hook: str
    setup: str | None
    development: str | None
    payoff: str
    summary: str | None
    chapters: list[dict[str, Any]]
    transcript_text: str
    score: int
    score_breakdown: dict[str, Any]
    tier: CandidateTier
    status: CandidateStatus
    discard_reason: str | None
    reason: str
    suggested_title: str | None
    claims: list[dict[str, Any]]
    sensitivity_flags: list[str]
    requires_review: bool
    channel_profile_id: uuid.UUID | None
    created_at: datetime


class SelectionJobOut(BaseModel):
    id: uuid.UUID
    status: str
    result: dict[str, Any] | None
    error_type: str | None
    error_message: str | None
    finished_at: datetime | None


class CandidatesOut(BaseModel):
    items: list[CandidateOut]
    last_job: SelectionJobOut | None


class AnalysisJobOut(BaseModel):
    job_id: uuid.UUID


class SpendOut(BaseModel):
    model: str
    model_cheap: str
    today_usd: Decimal
    month_usd: Decimal
    daily_limit_usd: Decimal
    monthly_limit_usd: Decimal
    calls_today: int
    exhausted_reason: str | None


@router.get("/discovery/videos/{video_id}/candidates")
def list_candidates(video_id: uuid.UUID, _: Authenticated, db: DbSession) -> CandidatesOut:
    items = clip_selection.list_candidates(db, video_id)
    job = clip_selection.last_selection_job(db, video_id)
    return CandidatesOut(
        items=[CandidateOut.model_validate(item) for item in items],
        last_job=SelectionJobOut(
            id=job.id,
            status=job.status,
            result=job.result,
            error_type=job.error_type,
            error_message=job.error_message,
            finished_at=job.finished_at,
        )
        if job
        else None,
    )


@router.post("/discovery/videos/{video_id}/analyze", status_code=status.HTTP_202_ACCEPTED)
def analyze_video(
    video_id: uuid.UUID, context: AdminWriter, request: Request, db: DbSession
) -> AnalysisJobOut:
    job = clip_selection.request_analysis(
        db, video_id, actor_id=context.user.id, ip=client_ip(request)
    )
    db.commit()
    try:
        jobs.enqueue(job)
    except Exception as exc:
        jobs.fail_job(db, job, "ENQUEUE_FAILED", "Falha ao enviar para a fila.")
        db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "A fila está indisponível. Tente de novo."
        ) from exc
    return AnalysisJobOut(job_id=job.id)


@router.get("/ai/spend")
def ai_spend(_: Authenticated, db: DbSession) -> SpendOut:
    """Quanto a IA custou hoje e no mês (UTC), contra os limites configurados.

    A chave da API fica só no worker: a API não sabe se ela existe. Um job pulado com
    LLM_NOT_CONFIGURED mostra a falta dela no detalhe do vídeo.
    """
    settings = get_settings()
    spend = ai_usage.current_spend(db)
    return SpendOut(
        model=settings.llm_model,
        model_cheap=settings.llm_model_cheap,
        today_usd=spend.today_usd,
        month_usd=spend.month_usd,
        daily_limit_usd=spend.daily_limit_usd,
        monthly_limit_usd=spend.monthly_limit_usd,
        calls_today=spend.calls_today,
        exhausted_reason=spend.exhausted_reason,
    )
