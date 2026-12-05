"""Edição dos cortes: do candidato aprovado ao vídeo final conferido (docs/adr/0011)."""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipforge_core.config import get_settings
from clipforge_core.domain.captions import caption_cues, to_srt, to_vtt
from clipforge_core.domain.clip_state import advance_clip
from clipforge_core.domain.clips import flatten_words
from clipforge_core.domain.editing import (
    INTRO_MS,
    OUTRO_MS,
    Segment,
    clean_overlay_text,
    output_duration_ms,
    plan_segments,
    remap_chapters,
    youtube_chapters,
)
from clipforge_core.domain.enums import (
    AssetKind,
    CandidateStatus,
    ClaimKind,
    ClipStatus,
    LicenseType,
)
from clipforge_core.domain.metadata import (
    MAX_DESCRIPTION_CHARS,
    MAX_TITLE_CHARS,
    Credit,
    RecentClip,
    authenticity,
    build_description,
    title_options,
)
from clipforge_core.domain.relevance import queue_priority
from clipforge_core.domain.thumbnail import ThumbnailLine, thumbnail_lines, thumbnail_words
from clipforge_core.models import (
    ChannelProfile,
    Clip,
    ClipCandidate,
    ProcessingJob,
    Source,
    SourceVideo,
)
from clipforge_core.queue import QueueName
from clipforge_core.services import jobs
from clipforge_core.services.audit import record_audit
from clipforge_core.services.channel_profiles import profile_for_source
from clipforge_core.services.clip_selection import load_segments
from clipforge_core.services.discovery import check_video_usage
from clipforge_core.services.errors import ConflictError, InvalidInputError, NotFoundError
from clipforge_core.services.media import get_active_transcript, get_asset

RENDER_CLIP_JOB = "media.render_clip"
# Um corte de 35 minutos em 1080p na CPU pode levar mais que a própria duração.
RENDER_TIMEOUT_SECONDS = 3 * 3600
RENDER_MAX_ATTEMPTS = 2
UNVERIFIED_KINDS = {ClaimKind.UNVERIFIED.value, ClaimKind.CLAIM.value, ClaimKind.SPECULATION.value}
DISCLAIMER = "Relato pessoal: as afirmações deste trecho não foram verificadas."
LICENSE_NOTES = {
    LicenseType.CC_BY_SA.value: "licença CC BY-SA, trecho editado",
    LicenseType.CC_BY.value: "licença CC BY, trecho editado",
    LicenseType.CC0.value: "domínio público (CC0)",
    LicenseType.PUBLIC_DOMAIN.value: "domínio público",
    LicenseType.EXPLICIT_PERMISSION.value: "com autorização",
    LicenseType.OWN_CONTENT.value: "conteúdo próprio",
}
REGENERABLE = {ClipStatus.READY_FOR_REVIEW, ClipStatus.REJECTED, ClipStatus.FAILED}
PUBLISHABLE_STATUSES = [
    ClipStatus.READY_FOR_REVIEW.value,
    ClipStatus.APPROVED.value,
    ClipStatus.SCHEDULED.value,
    ClipStatus.PUBLISHED.value,
]


def _candidate(session: Session, candidate_id: uuid.UUID) -> ClipCandidate:
    candidate = session.get(ClipCandidate, candidate_id)
    if candidate is None or candidate.superseded_at is not None:
        raise NotFoundError("Candidato não encontrado.")
    return candidate


def clip_title(candidate: ClipCandidate) -> str:
    return clean_overlay_text(
        candidate.suggested_title or candidate.summary or "Corte", max_length=200
    )


def request_render(
    session: Session, candidate_id: uuid.UUID, *, actor_id: uuid.UUID, ip: str | None
) -> tuple[Clip, ProcessingJob]:
    """Cria o corte (ou uma nova versão dele) e o job que gera o vídeo."""
    candidate = _candidate(session, candidate_id)
    if candidate.status != CandidateStatus.PROPOSED.value:
        raise ConflictError("Só um candidato proposto pode virar vídeo.")
    if not check_video_usage(session, candidate.source_video_id).allowed:
        raise ConflictError("Este vídeo não está liberado para uso.")
    if get_asset(session, candidate.source_video_id, AssetKind.ORIGINAL) is None:
        raise ConflictError("O vídeo não tem o arquivo original para editar.")

    clip = session.scalar(select(Clip).where(Clip.candidate_id == candidate.id).with_for_update())
    if clip is None:
        video = session.get(SourceVideo, candidate.source_video_id)
        assert video is not None
        profile_id = candidate.channel_profile_id
        if profile_id is None:
            profile = profile_for_source(session, video.source_id)
            profile_id = profile.id if profile else None
        clip = Clip(
            id=uuid.uuid4(),
            candidate_id=candidate.id,
            source_video_id=candidate.source_video_id,
            channel_profile_id=profile_id,
            status=ClipStatus.EDITING.value,
            title=clip_title(candidate),
            start_ms=candidate.start_ms,
            end_ms=candidate.end_ms,
            chapters=[],
            version=0,
            created_by=actor_id,
        )
        session.add(clip)
    else:
        current = ClipStatus(clip.status)
        if current is ClipStatus.EDITING:
            raise ConflictError("Este corte já está sendo gerado.")
        if current not in REGENERABLE:
            raise ConflictError("Um corte aprovado não pode ser gerado de novo.")
        clip.status = advance_clip(current, ClipStatus.EDITING).value
        clip.rejection_reason = None
    clip.version += 1
    session.flush()

    video = session.get(SourceVideo, clip.source_video_id)
    assert video is not None
    job = jobs.create_job(
        session,
        job_type=RENDER_CLIP_JOB,
        queue=QueueName.MEDIA.value,
        idempotency_key=f"{RENDER_CLIP_JOB}:{clip.id}:v{clip.version}",
        timeout_seconds=RENDER_TIMEOUT_SECONDS,
        max_attempts=RENDER_MAX_ATTEMPTS,
        entity_type="clip",
        entity_id=str(clip.id),
        priority=queue_priority(video.relevance_score),
    )
    assert job is not None
    record_audit(
        session,
        action="clip.render_requested",
        actor_id=actor_id,
        entity_type="clip",
        entity_id=clip.id,
        after={"candidate_id": str(candidate.id), "version": clip.version, "job_id": str(job.id)},
        ip=ip,
    )
    return clip, job


# Plano de renderização


@dataclass(frozen=True)
class RenderPlan:
    """Tudo o que o editor precisa, já decidido aqui; o worker só executa."""

    clip_id: uuid.UUID
    video_id: uuid.UUID
    version: int
    source_key: str
    segments: list[Segment]
    title: str
    context: str
    program: str
    credit: str
    outro: str
    call_to_action: str | None
    disclaimer: str | None
    brand_colors: dict[str, str]
    brand_icon: Path | None
    brand_name: str | None
    chapters: list[dict[str, Any]]
    srt: str = ""
    vtt: str = ""
    thumbnail_text: str = ""
    thumbnail_lines: list[ThumbnailLine] = field(default_factory=list)
    # Instante do arquivo original de onde sai o quadro da capa, quando há vídeo.
    thumbnail_frame_ms: int = 0
    summary: str | None = None
    title_options: list[str] = field(default_factory=list)
    episode: str = ""
    episode_url: str | None = None
    license_line: str = ""
    settings: dict[str, Any] = field(default_factory=dict)

    @property
    def expected_ms(self) -> int:
        return INTRO_MS + output_duration_ms(self.segments) + OUTRO_MS


def _brand_icon(profile: ChannelProfile | None) -> Path | None:
    """Só arquivos dentro de assets/brand: o caminho vem do banco e não é confiável."""
    if profile is None or not profile.brand_icon:
        return None
    root = get_settings().brand_assets_root.resolve()
    candidate = (root / profile.brand_icon).resolve()
    if root not in candidate.parents or not candidate.is_file():
        return None
    return candidate


LICENSE_LINES = {
    LicenseType.CC_BY_SA.value: (
        "Conteúdo sob licença Creative Commons BY-SA, conforme o episódio original. Este trecho "
        "foi editado (silêncios encurtados, abertura e encerramento) e segue sob a mesma licença."
    ),
    LicenseType.CC_BY.value: (
        "Conteúdo sob licença Creative Commons BY, conforme o episódio original. Este trecho foi "
        "editado (silêncios encurtados, abertura e encerramento)."
    ),
    LicenseType.CC0.value: "Conteúdo em domínio público (CC0).",
    LicenseType.PUBLIC_DOMAIN.value: "Conteúdo em domínio público.",
    LicenseType.OWN_CONTENT.value: "Conteúdo próprio.",
}


def _license_line(license_type: str, program: str) -> str:
    return LICENSE_LINES.get(license_type, f"Publicado com autorização de {program}.")


def _recent_clips(session: Session, clip: Clip) -> list[RecentClip]:
    """Os cortes recentes do mesmo canal, para o medidor de autenticidade."""
    if clip.channel_profile_id is None:
        return []
    rows = session.execute(
        select(Clip.title, Clip.source_video_id, Source.channel_name, Source.name)
        .join(SourceVideo, SourceVideo.id == Clip.source_video_id)
        .join(Source, Source.id == SourceVideo.source_id)
        .where(
            Clip.channel_profile_id == clip.channel_profile_id,
            Clip.id != clip.id,
            Clip.status.in_(PUBLISHABLE_STATUSES),
        )
        .order_by(Clip.updated_at.desc())
        .limit(20)
    )
    return [
        RecentClip(title, str(video_id), channel_name or name)
        for title, video_id, channel_name, name in rows
    ]


def _credit(video: SourceVideo, program: str) -> str:
    note = LICENSE_NOTES.get(video.license_type)
    episode = clean_overlay_text(video.title or "episódio", max_length=90)
    credit = f"Trecho de “{episode}”, de {program}"
    return f"{credit} · {note}" if note else credit


def build_plan(session: Session, clip_id: uuid.UUID) -> RenderPlan:
    clip = session.get(Clip, clip_id)
    if clip is None:
        raise NotFoundError("Corte não encontrado.")
    candidate = session.get(ClipCandidate, clip.candidate_id)
    video = session.get(SourceVideo, clip.source_video_id)
    assert candidate is not None and video is not None
    source = session.get(Source, video.source_id)
    assert source is not None
    original = get_asset(session, video.id, AssetKind.ORIGINAL)
    if original is None:
        raise NotFoundError("O vídeo não tem o arquivo original para editar.")
    transcript = get_active_transcript(session, video.id)
    words = flatten_words(load_segments(session, transcript.id)) if transcript else []
    segments = plan_segments(words, clip.start_ms, clip.end_ms)
    profile = (
        session.get(ChannelProfile, clip.channel_profile_id) if clip.channel_profile_id else None
    )
    program = clean_overlay_text(source.channel_name or source.name, max_length=80)
    unverified = any(claim.get("kind") in UNVERIFIED_KINDS for claim in candidate.claims)
    cues = caption_cues(words, segments, offset_ms=INTRO_MS)
    cover_words, keyword = thumbnail_words(
        candidate.thumbnail_text or "", candidate.thumbnail_keyword or "", fallback_title=clip.title
    )
    return RenderPlan(
        clip_id=clip.id,
        video_id=video.id,
        version=clip.version,
        source_key=original.storage_key,
        segments=segments,
        title=clip.title,
        context=clean_overlay_text(candidate.summary or "", max_length=300),
        program=program,
        credit=_credit(video, program),
        outro=f"Episódio completo: {program}",
        call_to_action=profile.call_to_action if profile else None,
        disclaimer=DISCLAIMER if unverified else None,
        brand_colors=dict(profile.brand_colors) if profile else {},
        brand_icon=_brand_icon(profile),
        brand_name=profile.name if profile else None,
        chapters=remap_chapters(candidate.chapters, clip.start_ms, segments, intro_ms=INTRO_MS),
        srt=to_srt(cues),
        vtt=to_vtt(cues),
        thumbnail_text=" ".join(cover_words),
        thumbnail_lines=thumbnail_lines(cover_words, keyword),
        thumbnail_frame_ms=clip.start_ms + (clip.end_ms - clip.start_ms) // 3,
        summary=candidate.summary,
        title_options=title_options(clip.title, candidate.title_options),
        episode=clean_overlay_text(video.title or "episódio", max_length=150),
        episode_url=video.source_url or source.url,
        license_line=_license_line(video.license_type, program),
        settings={
            "segments": len(segments),
            "removed_ms": (clip.end_ms - clip.start_ms) - output_duration_ms(segments),
            "intro_ms": INTRO_MS,
            "outro_ms": OUTRO_MS,
        },
    )


def render_key(plan: RenderPlan) -> str:
    return f"clips/{plan.clip_id}/v{plan.version}-{uuid.uuid4().hex[:8]}.mp4"


@dataclass(frozen=True)
class RenderedFile:
    storage_key: str
    sha256: str
    size_bytes: int
    captions: dict[str, str] = field(default_factory=dict)
    thumbnail_key: str | None = None


def record_render(
    session: Session,
    plan: RenderPlan,
    rendered: RenderedFile,
    qc: dict[str, Any],
) -> Clip:
    """Guarda o arquivo e o relatório; reprovado na checagem técnica, o corte falha com o motivo."""
    clip = session.scalar(select(Clip).where(Clip.id == plan.clip_id).with_for_update())
    assert clip is not None
    clip.render_storage_key = rendered.storage_key
    clip.captions = rendered.captions
    clip.thumbnail_storage_key = rendered.thumbnail_key
    clip.thumbnail_text = plan.thumbnail_text if rendered.thumbnail_key else None
    clip.sha256 = rendered.sha256
    clip.size_bytes = rendered.size_bytes
    clip.width = qc.get("width")
    clip.height = qc.get("height")
    duration = qc.get("duration_seconds")
    clip.duration_ms = round(duration * 1000) if duration else None
    clip.chapters = plan.chapters
    clip.qc_report = qc
    clip.render_settings = {**plan.settings, "brand": plan.brand_name}
    clip.title_options = plan.title_options
    clip.description = build_description(
        summary=plan.summary,
        chapters_text=youtube_chapters(plan.chapters),
        credit=Credit(
            program=plan.program,
            episode=plan.episode,
            episode_url=plan.episode_url,
            license_line=plan.license_line,
        ),
        disclaimer=plan.disclaimer,
        call_to_action=plan.call_to_action,
    )
    clip.authenticity = authenticity(
        clip.title, str(clip.source_video_id), plan.program, _recent_clips(session, clip)
    ).as_dict()
    status = advance_clip(ClipStatus(clip.status), ClipStatus.RENDERED)
    if qc.get("passed"):
        clip.status = advance_clip(status, ClipStatus.READY_FOR_REVIEW).value
    else:
        clip.status = advance_clip(status, ClipStatus.FAILED).value
        clip.rejection_reason = "; ".join(qc.get("problems") or []) or "Checagem técnica reprovada."
    return clip


# Leitura


def list_clips(
    session: Session, *, status: ClipStatus | None = None, limit: int = 100
) -> list[Clip]:
    query = select(Clip).order_by(Clip.updated_at.desc(), Clip.id)
    if status is not None:
        query = query.where(Clip.status == status.value)
    return list(session.scalars(query.limit(limit)))


def get_clip(session: Session, clip_id: uuid.UUID) -> Clip:
    clip = session.get(Clip, clip_id)
    if clip is None:
        raise NotFoundError("Corte não encontrado.")
    return clip


def clip_for_candidate(session: Session, candidate_id: uuid.UUID) -> Clip | None:
    return session.scalar(select(Clip).where(Clip.candidate_id == candidate_id))


# Revisão


def _reviewable(session: Session, clip_id: uuid.UUID) -> Clip:
    clip = session.scalar(select(Clip).where(Clip.id == clip_id).with_for_update())
    if clip is None:
        raise NotFoundError("Corte não encontrado.")
    if clip.status != ClipStatus.READY_FOR_REVIEW.value:
        raise ConflictError("Só um corte pronto para revisão pode ser aprovado ou rejeitado.")
    return clip


def approve_clip(
    session: Session,
    clip_id: uuid.UUID,
    *,
    title: str,
    description: str,
    contains_synthetic_media: bool,
    actor_id: uuid.UUID,
    ip: str | None,
) -> Clip:
    """Uma pessoa confere e aprova: só assim o corte segue para publicação (docs/adr/0015)."""
    clip = _reviewable(session, clip_id)
    if not check_video_usage(session, clip.source_video_id).allowed:
        raise ConflictError("Este vídeo deixou de estar liberado para uso.")
    if not (clip.qc_report or {}).get("passed") or clip.render_storage_key is None:
        raise ConflictError("O corte não passou na checagem técnica.")
    clean_title = clean_overlay_text(title, max_length=MAX_TITLE_CHARS + 1)
    if not clean_title or len(clean_title) > MAX_TITLE_CHARS:
        raise InvalidInputError(f"O título precisa ter de 1 a {MAX_TITLE_CHARS} caracteres.")
    if not description.strip() or len(description) > MAX_DESCRIPTION_CHARS:
        raise InvalidInputError(
            f"A descrição precisa ter de 1 a {MAX_DESCRIPTION_CHARS} caracteres."
        )
    before = {"title": clip.title, "description": clip.description, "status": clip.status}
    clip.title = clean_title
    clip.description = description.strip()
    clip.contains_synthetic_media = contains_synthetic_media
    clip.status = advance_clip(ClipStatus.READY_FOR_REVIEW, ClipStatus.APPROVED).value
    clip.reviewed_by = actor_id
    clip.reviewed_at = datetime.now(UTC)
    record_audit(
        session,
        action="clip.approved",
        actor_id=actor_id,
        entity_type="clip",
        entity_id=clip.id,
        before=before,
        after={
            "title": clip.title,
            "description": clip.description,
            "status": clip.status,
            "contains_synthetic_media": contains_synthetic_media,
        },
        ip=ip,
    )
    return clip


def reject_clip(
    session: Session, clip_id: uuid.UUID, *, reason: str, actor_id: uuid.UUID, ip: str | None
) -> Clip:
    clip = _reviewable(session, clip_id)
    clean_reason = clean_overlay_text(reason, max_length=1000)
    if not clean_reason:
        raise InvalidInputError("Informe o motivo da rejeição.")
    clip.status = advance_clip(ClipStatus.READY_FOR_REVIEW, ClipStatus.REJECTED).value
    clip.rejection_reason = clean_reason
    clip.reviewed_by = actor_id
    clip.reviewed_at = datetime.now(UTC)
    record_audit(
        session,
        action="clip.rejected",
        actor_id=actor_id,
        entity_type="clip",
        entity_id=clip.id,
        after={"status": clip.status, "reason": clean_reason},
        ip=ip,
    )
    return clip
