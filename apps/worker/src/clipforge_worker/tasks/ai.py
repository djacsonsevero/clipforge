"""Tarefas de IA. As regras ficam em clipforge_core.services.clip_selection."""

import uuid
from typing import Any

from sqlalchemy.orm import Session

from clipforge_ai import AnthropicProvider
from clipforge_core.config import get_settings
from clipforge_core.domain.llm import LLMProvider
from clipforge_core.models import ProcessingJob
from clipforge_core.queue import celery_app
from clipforge_core.services import clip_selection, media
from clipforge_worker.runner import WorkResult, run_job


def build_provider() -> LLMProvider | None:
    """Sem chave, não há fornecedor: o vídeo espera transcrito até a chave ser configurada."""
    key = get_settings().anthropic_api_key
    return AnthropicProvider(key.get_secret_value()) if key else None


def llm_configured() -> bool:
    return get_settings().anthropic_api_key is not None


def select_clips_work(session: Session, job: ProcessingJob) -> WorkResult:
    reason = media.blocked_by_gate(session, job)
    if reason:
        return WorkResult({"blocked_by_gate": reason}, skipped_reason=reason)
    provider = build_provider()
    if provider is None:
        return WorkResult({}, skipped_reason=clip_selection.NOT_CONFIGURED_REASON)
    result, paused = clip_selection.run_selection(
        session, uuid.UUID(str(job.entity_id)), provider, job
    )
    return WorkResult(result.as_dict(), skipped_reason=paused)


@celery_app.task(
    bind=True,
    name=clip_selection.SELECT_CLIPS_JOB,
    soft_time_limit=clip_selection.SELECT_TIMEOUT_SECONDS,
    time_limit=clip_selection.SELECT_TIMEOUT_SECONDS + 60,
)
def select_clips(self: Any, job_id: str) -> None:
    run_job(self, job_id, select_clips_work)
