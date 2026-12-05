"""Regras de arquivos e transcrição. Toda etapa confere o portão por vídeo antes de agir."""

import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from clipforge_core.config import get_settings
from clipforge_core.domain.acquisition import UrlNotAllowedError, check_direct_url
from clipforge_core.domain.enums import (
    AcquisitionMethod,
    AssetKind,
    LicenseType,
    PermissionStatus,
    SourcePlatform,
    VideoStatus,
)
from clipforge_core.domain.relevance import queue_priority
from clipforge_core.domain.transcript import TranscriptResult, average_confidence
from clipforge_core.domain.video_state import advance
from clipforge_core.models import (
    ProcessingJob,
    SourceVideo,
    Transcript,
    TranscriptSegment,
    VideoAsset,
)
from clipforge_core.queue import QueueName
from clipforge_core.services import clip_selection, jobs
from clipforge_core.services.audit import record_audit
from clipforge_core.services.channel_profiles import profile_for_source
from clipforge_core.services.discovery import check_video_usage
from clipforge_core.services.errors import ConflictError, InvalidInputError, NotFoundError
from clipforge_core.services.sources import get_source_view

DOWNLOAD_ASSET_JOB = "media.download_asset"
EXTRACT_AUDIO_JOB = "media.extract_audio"
TRANSCRIBE_JOB = "media.transcribe"
DOWNLOAD_TIMEOUT_SECONDS = 2 * 3600
EXTRACT_TIMEOUT_SECONDS = 15 * 60
TRANSCRIBE_TIMEOUT_SECONDS = 4 * 3600
DOWNLOAD_MAX_ATTEMPTS = 3
MEDIA_MAX_ATTEMPTS = 2
BYTES_PER_GB = 1024**3

DUPLICATE_FILE_MESSAGE = "Este arquivo já foi recebido em outro vídeo."


@dataclass(frozen=True)
class StoredFile:
    storage_key: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class StorageSummary:
    original_bytes: int
    audio_bytes: int
    original_count: int


def has_enough_space(free_bytes: int, needed_bytes: int = 0) -> bool:
    minimum = get_settings().storage_min_free_gb * BYTES_PER_GB
    return free_bytes - needed_bytes >= minimum


def _get_video(session: Session, video_id: uuid.UUID, *, lock: bool = False) -> SourceVideo:
    query = select(SourceVideo).where(SourceVideo.id == video_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    video = session.scalar(query)
    if video is None:
        raise NotFoundError("Vídeo não encontrado.")
    return video


def create_manual_video(
    session: Session, source_id: uuid.UUID, title: str, *, actor_id: uuid.UUID, ip: str | None
) -> SourceVideo:
    """Vídeo de acervo próprio ou de parceiro, que não vem de um catálogo."""
    view = get_source_view(session, source_id)
    if view.source.platform == SourcePlatform.YOUTUBE.value:
        raise ConflictError("Em fontes do YouTube, os vídeos vêm da descoberta.")
    if not view.decision.allowed or view.permission is None:
        raise ConflictError("Esta fonte não está liberada para uso.")
    status = advance(VideoStatus.DISCOVERED, VideoStatus.AUTHORIZED, VideoStatus.AWAITING_ASSET)
    video = SourceVideo(
        id=uuid.uuid4(),
        source_id=source_id,
        source_video_id=f"manual-{uuid.uuid4().hex}",
        source_url=view.source.url,
        source_channel=view.source.channel_name,
        title=title,
        permission_status=PermissionStatus.AUTHORIZED.value,
        license_type=LicenseType(view.permission.license_type).value,
        permission_reference=view.permission.permission_reference,
        permission_id=view.permission.id,
        processing_status=status.value,
        metadata_refreshed_at=datetime.now(UTC),
    )
    session.add(video)
    session.flush()
    record_audit(
        session,
        action="video.created",
        actor_id=actor_id,
        entity_type="video",
        entity_id=video.id,
        after={"title": title, "source_id": str(source_id)},
        ip=ip,
    )
    return video


def ensure_can_receive_asset(session: Session, video_id: uuid.UUID) -> SourceVideo:
    """O portão vem antes de aceitar um único byte."""
    video = _get_video(session, video_id)
    if not check_video_usage(session, video_id).allowed:
        raise ConflictError("Este vídeo não está liberado para uso.")
    if video.processing_status != VideoStatus.AWAITING_ASSET.value:
        raise ConflictError("Este vídeo não está aguardando arquivo.")
    return video


def original_key(video_id: uuid.UUID, extension: str) -> str:
    return f"videos/{video_id}/original-{uuid.uuid4().hex}.{extension}"


def audio_key(video_id: uuid.UUID) -> str:
    return f"videos/{video_id}/audio-{uuid.uuid4().hex}.wav"


def _create_extract_job(session: Session, video: SourceVideo) -> ProcessingJob:
    video_id = video.id
    job = jobs.create_job(
        session,
        job_type=EXTRACT_AUDIO_JOB,
        queue=QueueName.MEDIA.value,
        # O estado do vídeo, travado por quem chama, é o que impede pedidos simultâneos.
        idempotency_key=f"{EXTRACT_AUDIO_JOB}:{video_id}:{uuid.uuid4().hex}",
        timeout_seconds=EXTRACT_TIMEOUT_SECONDS,
        max_attempts=MEDIA_MAX_ATTEMPTS,
        entity_type="video",
        entity_id=str(video_id),
        priority=queue_priority(video.relevance_score),
    )
    assert job is not None
    return job


def _insert_asset(
    session: Session,
    video_id: uuid.UUID,
    stored: StoredFile,
    *,
    method: AcquisitionMethod,
    acquired_from: str | None,
    actor_id: uuid.UUID | None,
) -> None:
    asset = VideoAsset(
        source_video_id=video_id,
        kind=AssetKind.ORIGINAL.value,
        acquisition_method=method.value,
        acquired_from=acquired_from,
        acquired_by=actor_id,
        storage_key=stored.storage_key,
        sha256=stored.sha256,
        size_bytes=stored.size_bytes,
    )
    try:
        with session.begin_nested():
            session.add(asset)
    except IntegrityError as exc:
        raise ConflictError(DUPLICATE_FILE_MESSAGE) from exc


def register_upload(
    session: Session,
    video_id: uuid.UUID,
    stored: StoredFile,
    *,
    filename: str,
    actor_id: uuid.UUID,
    ip: str | None,
) -> ProcessingJob:
    """Reconfere tudo após o envio, que pode levar horas. Se falhar, quem chama apaga o arquivo."""
    video = _get_video(session, video_id, lock=True)
    ensure_can_receive_asset(session, video_id)
    _insert_asset(
        session,
        video_id,
        stored,
        method=AcquisitionMethod.MANUAL_UPLOAD,
        acquired_from=filename,
        actor_id=actor_id,
    )
    video.processing_status = advance(
        VideoStatus.AWAITING_ASSET, VideoStatus.DOWNLOADING, VideoStatus.DOWNLOADED
    ).value
    record_audit(
        session,
        action="video.asset_uploaded",
        actor_id=actor_id,
        entity_type="video",
        entity_id=video_id,
        after={"filename": filename, "sha256": stored.sha256, "size_bytes": stored.size_bytes},
        ip=ip,
    )
    return _create_extract_job(session, video)


def request_direct_url(
    session: Session, video_id: uuid.UUID, url: str, *, actor_id: uuid.UUID, ip: str | None
) -> ProcessingJob:
    try:
        check_direct_url(url)
    except UrlNotAllowedError as exc:
        raise InvalidInputError(exc.message) from exc
    video = _get_video(session, video_id, lock=True)
    ensure_can_receive_asset(session, video_id)
    video.processing_status = advance(VideoStatus.AWAITING_ASSET, VideoStatus.DOWNLOADING).value
    job = jobs.create_job(
        session,
        job_type=DOWNLOAD_ASSET_JOB,
        queue=QueueName.MEDIA.value,
        idempotency_key=f"{DOWNLOAD_ASSET_JOB}:{video_id}:{uuid.uuid4().hex}",
        timeout_seconds=DOWNLOAD_TIMEOUT_SECONDS,
        max_attempts=DOWNLOAD_MAX_ATTEMPTS,
        entity_type="video",
        entity_id=str(video_id),
        payload={"url": url},
        priority=queue_priority(video.relevance_score),
    )
    assert job is not None
    record_audit(
        session,
        action="video.asset_url_requested",
        actor_id=actor_id,
        entity_type="video",
        entity_id=video_id,
        after={"url": url, "job_id": str(job.id)},
        ip=ip,
    )
    return job


def complete_download(
    session: Session, job: ProcessingJob, stored: StoredFile, *, url: str
) -> ProcessingJob:
    video_id = uuid.UUID(str(job.entity_id))
    video = _get_video(session, video_id, lock=True)
    _insert_asset(
        session,
        video_id,
        stored,
        method=AcquisitionMethod.DIRECT_URL,
        acquired_from=url,
        actor_id=None,
    )
    video.processing_status = advance(VideoStatus.DOWNLOADING, VideoStatus.DOWNLOADED).value
    return _create_extract_job(session, video)


def request_retry(
    session: Session, video_id: uuid.UUID, *, actor_id: uuid.UUID, ip: str | None
) -> ProcessingJob | None:
    """Volta um vídeo com falha. Sem arquivo, ele aguarda outro envio e não há job a criar."""
    video = _get_video(session, video_id, lock=True)
    if video.processing_status != VideoStatus.FAILED.value:
        raise ConflictError("Só um vídeo com falha pode ser repetido.")
    if not check_video_usage(session, video_id).allowed:
        raise ConflictError("Este vídeo não está liberado para uso.")
    original = get_asset(session, video_id, AssetKind.ORIGINAL)
    transcribed = get_active_transcript(session, video_id) is not None
    current = VideoStatus.FAILED
    if transcribed:
        # Já transcrito: a falha foi na análise, e só ela precisa ser refeita.
        target = VideoStatus.TRANSCRIBED
    else:
        target = VideoStatus.DOWNLOADED if original else VideoStatus.AWAITING_ASSET
    video.processing_status = advance(current, target).value
    video.rejection_reason = None
    record_audit(
        session,
        action="video.retry_requested",
        actor_id=actor_id,
        entity_type="video",
        entity_id=video_id,
        ip=ip,
    )
    if transcribed:
        return clip_selection.create_selection_job(session, video, f"retry:{uuid.uuid4().hex}")
    return _create_extract_job(session, video) if original else None


def get_asset(session: Session, video_id: uuid.UUID, kind: AssetKind) -> VideoAsset | None:
    return session.scalar(
        select(VideoAsset).where(
            VideoAsset.source_video_id == video_id, VideoAsset.kind == kind.value
        )
    )


def list_assets(session: Session, video_id: uuid.UUID) -> list[VideoAsset]:
    _get_video(session, video_id)
    return list(
        session.scalars(
            select(VideoAsset)
            .where(VideoAsset.source_video_id == video_id)
            .order_by(VideoAsset.created_at)
        )
    )


def blocked_by_gate(session: Session, job: ProcessingJob) -> str | None:
    """Permissão revogada com o job na fila: não processa, e o vídeo pode ser repetido depois."""
    video_id = uuid.UUID(str(job.entity_id))
    decision = check_video_usage(session, video_id)
    if decision.allowed:
        return None
    reason = decision.reason.value if decision.reason else PermissionStatus.REJECTED.value
    session.execute(
        update(SourceVideo)
        .where(
            SourceVideo.id == video_id, SourceVideo.processing_status.in_(jobs.FAILABLE_STATUSES)
        )
        .values(processing_status=VideoStatus.FAILED.value, rejection_reason=reason)
    )
    return reason


def start_processing(session: Session, video_id: uuid.UUID) -> VideoAsset:
    video = _get_video(session, video_id, lock=True)
    if video.processing_status == VideoStatus.DOWNLOADED.value:
        video.processing_status = advance(VideoStatus.DOWNLOADED, VideoStatus.TRANSCRIBING).value
    original = get_asset(session, video_id, AssetKind.ORIGINAL)
    if original is None:
        raise NotFoundError("Vídeo sem arquivo original.")
    return original


def record_duration(session: Session, video_id: uuid.UUID, seconds: int | None) -> None:
    """Vídeos de acervo só conhecem a duração quando o arquivo chega; a do catálogo prevalece."""
    video = _get_video(session, video_id)
    if video.duration_seconds is None:
        video.duration_seconds = seconds


def save_audio(
    session: Session, job: ProcessingJob, stored: StoredFile, *, source_asset: VideoAsset
) -> None:
    session.add(
        VideoAsset(
            source_video_id=uuid.UUID(str(job.entity_id)),
            kind=AssetKind.AUDIO.value,
            acquisition_method=AcquisitionMethod.DERIVED.value,
            acquired_from=str(source_asset.id),
            storage_key=stored.storage_key,
            sha256=stored.sha256,
            size_bytes=stored.size_bytes,
            codec="pcm_s16le",
            duration_seconds=source_asset.duration_seconds,
        )
    )


def create_transcribe_job(
    session: Session, video_id: uuid.UUID, parent: ProcessingJob
) -> ProcessingJob:
    """Herda a prioridade do job anterior: o vídeo é o mesmo."""
    job = jobs.create_job(
        session,
        job_type=TRANSCRIBE_JOB,
        queue=QueueName.MEDIA.value,
        idempotency_key=f"{TRANSCRIBE_JOB}:{video_id}:{parent.id}",
        timeout_seconds=TRANSCRIBE_TIMEOUT_SECONDS,
        max_attempts=MEDIA_MAX_ATTEMPTS,
        entity_type="video",
        entity_id=str(video_id),
        priority=parent.priority,
    )
    assert job is not None
    return job


def transcription_glossary(session: Session, video_id: uuid.UUID) -> list[str]:
    """Nomes próprios e termos do perfil do canal, que o Whisper costuma errar."""
    video = _get_video(session, video_id)
    profile = profile_for_source(session, video.source_id)
    return list(profile.glossary) if profile else []


def transcription_language(session: Session, video_id: uuid.UUID) -> str | None:
    """O Whisper usa o idioma sem a região: pt-BR vira pt."""
    video = _get_video(session, video_id)
    return get_source_view(session, video.source_id).source.language.split("-")[0]


def save_transcript(
    session: Session,
    video_id: uuid.UUID,
    result: TranscriptResult,
    *,
    engine: str,
    model: str,
    processing_seconds: int,
) -> Transcript:
    video = _get_video(session, video_id, lock=True)
    session.execute(
        update(Transcript)
        .where(Transcript.source_video_id == video_id, Transcript.is_active)
        .values(is_active=False)
    )
    transcript = Transcript(
        source_video_id=video_id,
        engine=engine,
        model=model,
        language=result.language,
        avg_confidence=average_confidence(result.segments),
        processing_seconds=processing_seconds,
    )
    session.add(transcript)
    session.flush()
    session.add_all(
        TranscriptSegment(
            transcript_id=transcript.id,
            seq=seq,
            start_ms=segment.start_ms,
            end_ms=segment.end_ms,
            text=segment.text,
            confidence=segment.confidence,
            words=[asdict(word) for word in segment.words],
        )
        for seq, segment in enumerate(result.segments)
    )
    video.processing_status = advance(VideoStatus.TRANSCRIBING, VideoStatus.TRANSCRIBED).value
    return transcript


def get_active_transcript(session: Session, video_id: uuid.UUID) -> Transcript | None:
    _get_video(session, video_id)
    return session.scalar(
        select(Transcript).where(Transcript.source_video_id == video_id, Transcript.is_active)
    )


def list_segments(
    session: Session, transcript_id: uuid.UUID, *, limit: int, offset: int
) -> tuple[list[TranscriptSegment], int]:
    query = select(TranscriptSegment).where(TranscriptSegment.transcript_id == transcript_id)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(query.order_by(TranscriptSegment.seq).limit(limit).offset(offset))
    return list(rows), total


def storage_summary(session: Session) -> StorageSummary:
    rows = session.execute(
        select(VideoAsset.kind, func.sum(VideoAsset.size_bytes), func.count()).group_by(
            VideoAsset.kind
        )
    ).all()
    totals = {kind: (int(size or 0), int(count)) for kind, size, count in rows}
    original = totals.get(AssetKind.ORIGINAL.value, (0, 0))
    audio = totals.get(AssetKind.AUDIO.value, (0, 0))
    return StorageSummary(
        original_bytes=original[0], audio_bytes=audio[0], original_count=original[1]
    )
