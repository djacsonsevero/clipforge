"""Geração do vídeo final de um corte. As regras ficam em clipforge_core.services.editing."""

import tempfile
import uuid
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy.orm import Session

from clipforge_core.domain.editing import INTRO_MS
from clipforge_core.models import Clip, ProcessingJob
from clipforge_core.queue import celery_app
from clipforge_core.services import editing, jobs
from clipforge_core.services.discovery import check_video_usage
from clipforge_storage import sha256_of
from clipforge_video import (
    Brand,
    RenderSpec,
    ThumbnailSpec,
    has_motion_video,
    inspect_output,
    inspect_thumbnail,
    render,
    render_thumbnail,
)
from clipforge_worker.runner import WorkResult, run_job
from clipforge_worker.tasks.media import _ensure_space, build_storage

# Margem de folga para o arquivo final: um corte de 35 min em 1080p fica abaixo de 2 GB.
RENDER_SPACE_BYTES = 2 * 1024**3
QC_TIMEOUT_SECONDS = 1800
THUMBNAIL_TIMEOUT_SECONDS = 120
logger = structlog.get_logger(__name__)


def _spec(plan: editing.RenderPlan, source: Path) -> RenderSpec:
    return RenderSpec(
        source=source,
        has_video=has_motion_video(source),
        segments=plan.segments,
        title=plan.title,
        context=plan.context,
        program=plan.program,
        credit=plan.credit,
        outro=plan.outro,
        call_to_action=plan.call_to_action,
        disclaimer=plan.disclaimer,
        brand=Brand(colors=plan.brand_colors, icon=plan.brand_icon, name=plan.brand_name),
        chapters=main_chapters(plan.chapters),
    )


def main_chapters(chapters: list[dict[str, Any]]) -> list[tuple[float, str]]:
    """Capítulos no tempo do trecho principal: o vídeo final começa com a abertura."""
    result = []
    for index, chapter in enumerate(chapters):
        start = 0 if index == 0 else max(int(chapter.get("start_ms", 0)) - INTRO_MS, 0)
        result.append((start / 1000, str(chapter.get("title", ""))))
    return result


def _write_captions(storage: Any, video_key: str, plan: editing.RenderPlan) -> dict[str, str]:
    """SRT e VTT ao lado do MP4, com o mesmo nome; sem fala transcrita, não há legenda."""
    if not plan.srt:
        return {}
    keys: dict[str, str] = {}
    for extension, content in (("srt", plan.srt), ("vtt", plan.vtt)):
        key = video_key.removesuffix(".mp4") + f".{extension}"
        storage.path_for(key).write_text(content, encoding="utf-8")
        keys[extension] = key
    return keys


def _thumbnail(
    storage: Any, video_key: str, plan: editing.RenderPlan, spec: RenderSpec
) -> str | None:
    """A capa é um extra: se falhar, o corte segue sem ela e o motivo fica no log."""
    key = video_key.removesuffix(".mp4") + ".jpg"
    target = storage.path_for(key)
    try:
        with tempfile.TemporaryDirectory(prefix="capa-") as workdir:
            render_thumbnail(
                ThumbnailSpec(
                    source=spec.source,
                    has_video=spec.has_video,
                    frame_at_seconds=plan.thumbnail_frame_ms / 1000,
                    lines=plan.thumbnail_lines,
                    program=plan.program,
                    brand=spec.brand,
                ),
                target,
                Path(workdir),
                timeout=THUMBNAIL_TIMEOUT_SECONDS,
            )
        report = inspect_thumbnail(target)
    except Exception:
        logger.exception("thumbnail_failed", clip_id=str(plan.clip_id))
        storage.delete(key)
        return None
    if not report["passed"]:
        logger.warning("thumbnail_rejected", clip_id=str(plan.clip_id), problems=report["problems"])
        storage.delete(key)
        return None
    return key


def render_clip_work(session: Session, job: ProcessingJob) -> WorkResult:
    clip = session.get(Clip, uuid.UUID(str(job.entity_id)))
    if clip is None:
        return WorkResult({}, skipped_reason="CLIP_NOT_FOUND")
    decision = check_video_usage(session, clip.source_video_id)
    if not decision.allowed:
        reason = decision.reason.value if decision.reason else "NOT_ALLOWED"
        return WorkResult({"blocked_by_gate": reason}, skipped_reason=reason)
    plan = editing.build_plan(session, clip.id)
    # Encerra a transação: a renderização pode levar horas.
    session.commit()

    storage = build_storage()
    _ensure_space(storage, RENDER_SPACE_BYTES)
    key = editing.render_key(plan)
    target = storage.path_for(key)
    target.parent.mkdir(parents=True, exist_ok=True)
    spec = _spec(plan, storage.path_for(plan.source_key))
    report = jobs.ProgressReporter(job.id)
    try:
        with tempfile.TemporaryDirectory(prefix="render-") as workdir:
            render(
                spec,
                target,
                Path(workdir),
                timeout=job.timeout_seconds - 120,
                on_progress=lambda fraction: report(fraction * 0.95),
            )
        qc = inspect_output(
            target, expected_seconds=plan.expected_ms / 1000, timeout=QC_TIMEOUT_SECONDS
        ).as_dict()
    except Exception:
        storage.delete(key)
        raise

    # A permissão pode ter sido revogada durante a renderização.
    if not check_video_usage(session, clip.source_video_id).allowed:
        storage.delete(key)
        return WorkResult({"blocked_by_gate": "REVOKED_DURING_RENDER"}, skipped_reason="REVOKED")
    captions = _write_captions(storage, key, plan)
    thumbnail_key = _thumbnail(storage, key, plan, spec)
    saved = editing.record_render(
        session,
        plan,
        editing.RenderedFile(
            storage_key=key,
            sha256=sha256_of(target),
            size_bytes=target.stat().st_size,
            captions=captions,
            thumbnail_key=thumbnail_key,
        ),
        qc,
    )
    return WorkResult(
        {
            "status": saved.status,
            "duration_seconds": qc.get("duration_seconds"),
            "integrated_lufs": qc.get("integrated_lufs"),
            "qc_passed": qc.get("passed"),
            "removed_seconds": round(plan.settings.get("removed_ms", 0) / 1000, 1),
            "size_bytes": target.stat().st_size,
        }
    )


@celery_app.task(
    bind=True,
    name=editing.RENDER_CLIP_JOB,
    soft_time_limit=editing.RENDER_TIMEOUT_SECONDS,
    time_limit=editing.RENDER_TIMEOUT_SECONDS + 120,
)
def render_clip(self: Any, job_id: str) -> None:
    # Estourar o tempo de uma renderização longa não melhora repetindo.
    run_job(self, job_id, render_clip_work, retry_on_timeout=False)
