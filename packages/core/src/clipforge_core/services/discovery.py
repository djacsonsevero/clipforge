"""Discovery Engine: busca metadados de fontes liberadas, sem duplicar e sem baixar arquivos."""

import uuid
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import UnaryExpression, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from clipforge_core.config import get_settings
from clipforge_core.domain.audience import AudienceSample, demand_score, outlier_ratios
from clipforge_core.domain.catalog import VideoCatalog, VideoFacts
from clipforge_core.domain.enums import (
    LicenseType,
    PermissionStatus,
    PlatformLicense,
    SourceCategory,
    SourcePlatform,
    VideoStatus,
)
from clipforge_core.domain.origin import OriginReason, check_origin
from clipforge_core.domain.permissions import (
    LICENSE_RULES,
    DenialReason,
    PermissionDecision,
    VideoLicenseDecision,
    evaluate_video_license,
)
from clipforge_core.domain.relevance import RelevanceInput, pre_score, with_demand
from clipforge_core.domain.video_state import advance
from clipforge_core.models import ProcessingJob, Source, SourceVideo
from clipforge_core.queue import QueueName
from clipforge_core.services import jobs
from clipforge_core.services.audit import record_audit
from clipforge_core.services.errors import ConflictError, NotFoundError
from clipforge_core.services.quota import quota_status
from clipforge_core.services.sources import SourceView, get_source_view

DISCOVER_SOURCE_JOB = "discovery.discover_source"
REFRESH_METADATA_JOB = "discovery.refresh_metadata"
DISCOVER_TIMEOUT_SECONDS = 300
REFRESH_TIMEOUT_SECONDS = 600
DISCOVER_MAX_ATTEMPTS = 3

BATCH_SIZE = 50
# Atualiza com folga, para uma semana de falhas não estourar o limite de retenção.
REFRESH_MARGIN_DAYS = 5
REFRESH_MAX_VIDEOS = 1000


@dataclass
class DiscoveryResult:
    pages: int = 0
    seen: int = 0
    inserted: int = 0
    already_known: int = 0
    skipped_live: int = 0
    unavailable: int = 0
    rejected: int = 0
    denied_reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RefreshResult:
    purged: int = 0
    refreshed: int = 0
    unavailable: int = 0
    rejected: int = 0
    reinstated: int = 0

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class VideoView:
    video: SourceVideo
    decision: PermissionDecision


def _platform_license(video: SourceVideo) -> PlatformLicense | None:
    return PlatformLicense(video.platform_license) if video.platform_license else None


def _evaluate_license(
    view: SourceView, platform_license: PlatformLicense | None, *, licensed_content: bool
) -> VideoLicenseDecision:
    """Só o YouTube declara licença por vídeo: nas demais fontes, vale o registro da fonte."""
    assert view.permission is not None
    source_license = LicenseType(view.permission.license_type)
    if view.source.platform != SourcePlatform.YOUTUBE.value:
        return VideoLicenseDecision(allowed=True, license_type=source_license)
    return evaluate_video_license(
        source_license, platform_license, licensed_content=licensed_content
    )


def decide_video(view: SourceView, video: SourceVideo) -> PermissionDecision:
    """Fonte liberada e licença do vídeo compatível; vale o mais restritivo dos dois."""
    if not view.decision.allowed or view.permission is None:
        return view.decision
    license_decision = _evaluate_license(
        view, _platform_license(video), licensed_content=video.licensed_content
    )
    if not license_decision.allowed:
        return PermissionDecision(
            allowed=False,
            effective_status=PermissionStatus.REJECTED,
            reason=license_decision.reason,
        )
    rule = LICENSE_RULES[license_decision.license_type]
    return replace(
        view.decision,
        requires_attribution=view.decision.requires_attribution or rule.attribution,
        requires_share_alike=view.decision.requires_share_alike or rule.share_alike,
    )


def check_video_usage(session: Session, video_id: uuid.UUID) -> PermissionDecision:
    """O portão por vídeo: toda etapa que usa o material de um vídeo passa por aqui."""
    video = session.get(SourceVideo, video_id)
    if video is None:
        raise NotFoundError("Vídeo não encontrado.")
    return decide_video(get_source_view(session, video.source_id), video)


def _permission_columns(view: SourceView, decision: VideoLicenseDecision) -> dict[str, Any]:
    assert view.permission is not None
    return {
        "permission_status": (
            PermissionStatus.AUTHORIZED.value
            if decision.allowed
            else PermissionStatus.REJECTED.value
        ),
        "license_type": decision.license_type.value,
        "permission_reference": view.permission.permission_reference,
        "permission_id": view.permission.id,
        "rejection_reason": decision.reason.value if decision.reason else None,
    }


def _metadata_columns(facts: VideoFacts, category: SourceCategory, now: datetime) -> dict[str, Any]:
    relevance = pre_score(
        RelevanceInput(
            title=facts.title,
            description=facts.description,
            tags=facts.tags,
            category=category,
            duration_seconds=facts.duration_seconds,
            published_at=facts.published_at,
        ),
        now=now,
    )
    return {
        "source_url": facts.url,
        "source_channel": facts.channel_title,
        "source_channel_id": facts.channel_id,
        "title": facts.title,
        "description": facts.description,
        "published_at": facts.published_at,
        "duration_seconds": facts.duration_seconds,
        "platform_license": facts.platform_license.value if facts.platform_license else None,
        "licensed_content": facts.licensed_content,
        "view_count": facts.view_count,
        "relevance_score": relevance.score,
        "relevance_breakdown": relevance.breakdown,
        "metadata_refreshed_at": now,
        "metadata_purged_at": None,
    }


def origin_reason(facts: VideoFacts) -> OriginReason | None:
    """Só episódios completos dos canais originais viram cortes (docs/adr/0010)."""
    return check_origin(
        title=facts.title,
        channel_title=facts.channel_title,
        duration_seconds=facts.duration_seconds,
        min_duration_seconds=get_settings().source_min_duration_minutes * 60,
    )


def _insert_video(
    session: Session, view: SourceView, facts: VideoFacts, now: datetime
) -> bool | None:
    """Devolve se o vídeo foi aceito, ou None se já existia: o índice único impede duplicar."""
    decision = _evaluate_license(
        view, facts.platform_license, licensed_content=facts.licensed_content
    )
    origin = origin_reason(facts) if decision.allowed else None
    accepted = decision.allowed and origin is None
    # Sem provider de download (ADR-0004), um vídeo autorizado fica aguardando o arquivo.
    status = (
        advance(VideoStatus.DISCOVERED, VideoStatus.AUTHORIZED, VideoStatus.AWAITING_ASSET)
        if accepted
        else advance(VideoStatus.DISCOVERED, VideoStatus.REJECTED)
    )
    columns = _permission_columns(view, decision)
    if origin is not None:
        columns["rejection_reason"] = origin.value
    inserted = session.execute(
        insert(SourceVideo)
        .values(
            id=uuid.uuid4(),
            source_id=view.source.id,
            source_video_id=facts.video_id,
            processing_status=status.value,
            **_metadata_columns(facts, SourceCategory(view.source.category), now),
            **columns,
        )
        .on_conflict_do_nothing(index_elements=["source_id", "source_video_id"])
        .returning(SourceVideo.id)
    ).scalar_one_or_none()
    return accepted if inserted is not None else None


def discover_source(
    session: Session,
    source_id: uuid.UUID,
    catalog: VideoCatalog,
    *,
    now: datetime | None = None,
) -> DiscoveryResult:
    """Confere o portão antes de qualquer chamada externa. Salva o progresso a cada página."""
    moment = now or datetime.now(UTC)
    result = DiscoveryResult()
    view = get_source_view(session, source_id)
    if not view.decision.allowed:
        result.denied_reason = (view.decision.reason or DenialReason.STATUS_NOT_AUTHORIZED).value
        return result
    if view.source.platform != SourcePlatform.YOUTUBE.value:
        result.denied_reason = "PLATFORM_NOT_SUPPORTED"
        return result

    # Marca antes de chamar a API, para uma fonte com erro não ser repetida a cada minuto.
    view.source.last_polled_at = moment
    source_url = view.source.url
    session.commit()

    limit = get_settings().discovery_max_videos_per_poll
    for page in catalog.iter_video_id_pages(source_url):
        # Relê do banco: a fonte pode ter sido arquivada ou revogada durante a busca.
        session.expire_all()
        view = get_source_view(session, source_id)
        if not view.decision.allowed:
            # A permissão foi revogada no meio da busca.
            result.denied_reason = (view.decision.reason or DenialReason.EXPIRED).value
            break
        page_ids = page[: limit - result.seen]
        result.pages += 1
        result.seen += len(page_ids)
        known = set(
            session.scalars(
                select(SourceVideo.source_video_id).where(
                    SourceVideo.source_id == source_id,
                    SourceVideo.source_video_id.in_(page_ids),
                )
            )
        )
        result.already_known += len(known)
        new_ids = [video_id for video_id in page_ids if video_id not in known]
        if new_ids:
            channels = _store_new_videos(session, view, new_ids, catalog, moment, result)
            update_audience(session, channels, now=moment)
        session.commit()
        # A lista vem do mais novo para o mais antigo: achar um conhecido encerra a busca.
        if known or result.seen >= limit:
            break
    return result


def _store_new_videos(
    session: Session,
    view: SourceView,
    video_ids: list[str],
    catalog: VideoCatalog,
    now: datetime,
    result: DiscoveryResult,
) -> set[str]:
    """Devolve os canais que ganharam vídeos, para recalcular a mediana de cada um."""
    found = catalog.get_videos(video_ids)
    result.unavailable += len(video_ids) - len(found)
    channels: set[str] = set()
    for facts in found:
        if facts.is_live:
            result.skipped_live += 1
            continue
        accepted = _insert_video(session, view, facts, now)
        if accepted is None:
            result.already_known += 1
            continue
        result.inserted += 1
        if facts.channel_id:
            channels.add(facts.channel_id)
        if not accepted:
            result.rejected += 1
    return channels


CUT_REASONS = frozenset({OriginReason.CUT_VIDEO.value, OriginReason.CUT_CHANNEL.value})


def _is_full_episode(video: SourceVideo, min_seconds: int) -> bool:
    if video.rejection_reason in CUT_REASONS:
        return False
    return video.duration_seconds is None or video.duration_seconds >= min_seconds


def update_audience(session: Session, channel_ids: Iterable[str], *, now: datetime) -> None:
    """Recalcula a razão de outlier e a demanda de todos os vídeos de cada canal.

    Um vídeo novo muda a mediana do canal, então os vizinhos também mudam. Vídeos expurgados ficam
    de fora: eles já não têm dados da API.

    Só episódios completos entram na comparação (docs/adr/0010): Shorts e cortes do próprio canal
    têm outra escala de views e derrubariam a mediana, inflando a razão de todo episódio. Eles
    ficam sem razão.
    """
    min_seconds = get_settings().source_min_duration_minutes * 60
    for channel_id in sorted(set(channel_ids)):
        videos = session.scalars(
            select(SourceVideo).where(
                SourceVideo.source_channel_id == channel_id,
                SourceVideo.metadata_purged_at.is_(None),
            )
        ).all()
        comparable = [video for video in videos if _is_full_episode(video, min_seconds)]
        ratios = outlier_ratios(
            [
                AudienceSample(video.source_video_id, video.view_count, video.published_at)
                for video in comparable
            ],
            now=now,
        )
        for video in videos:
            ratio = ratios.get(video.source_video_id)
            video.outlier_ratio = ratio
            if video.relevance_breakdown is not None:
                demand = demand_score(ratio) if ratio is not None else None
                relevance = with_demand(video.relevance_breakdown, demand)
                video.relevance_score = relevance.score
                video.relevance_breakdown = relevance.breakdown


def _refresh_cutoff(now: datetime) -> datetime:
    max_age = get_settings().youtube_metadata_max_age_days
    return now - timedelta(days=max_age - REFRESH_MARGIN_DAYS)


def _purge_cutoff(now: datetime) -> datetime:
    return now - timedelta(days=get_settings().youtube_metadata_max_age_days)


PURGED_COLUMNS: dict[str, Any] = {
    "source_channel": None,
    "source_channel_id": None,
    "title": None,
    "description": None,
    "published_at": None,
    "duration_seconds": None,
    "platform_license": None,
    "licensed_content": False,
    "view_count": None,
    "outlier_ratio": None,
    "relevance_score": None,
    "relevance_breakdown": None,
}


def _catalog_videos() -> Any:
    """Vídeos de acervo não vêm de API: não há o que atualizar nem regra de retenção."""
    return SourceVideo.source_id.in_(
        select(Source.id).where(Source.platform == SourcePlatform.YOUTUBE.value)
    )


def purge_expired_metadata(session: Session, *, now: datetime) -> int:
    """Passou do limite sem atualizar: apaga os dados da API e mantém só o rastro de origem.

    Sem a licença registrada, o portão por vídeo passa a negar as fontes de licença pública.
    """
    rows = session.execute(
        update(SourceVideo)
        .where(
            _catalog_videos(),
            SourceVideo.metadata_refreshed_at <= _purge_cutoff(now),
            SourceVideo.metadata_purged_at.is_(None),
        )
        .values(metadata_purged_at=now, **PURGED_COLUMNS)
        .returning(SourceVideo.id)
    ).all()
    return len(rows)


def _videos_due_query(now: datetime) -> Any:
    return select(SourceVideo).where(
        _catalog_videos(),
        SourceVideo.metadata_refreshed_at <= _refresh_cutoff(now),
        SourceVideo.unavailable_at.is_(None),
    )


def _chunks(items: list[SourceVideo], size: int) -> Iterator[list[SourceVideo]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def refresh_metadata(
    session: Session, catalog: VideoCatalog | None, *, now: datetime | None = None
) -> RefreshResult:
    """Sem catálogo (sem chave ou sem cota) ainda expurga o que passou do limite."""
    moment = now or datetime.now(UTC)
    result = RefreshResult(purged=purge_expired_metadata(session, now=moment))
    session.commit()
    if catalog is None:
        return result

    due = list(
        session.scalars(
            _videos_due_query(moment)
            .order_by(SourceVideo.metadata_refreshed_at)
            .limit(REFRESH_MAX_VIDEOS)
        )
    )
    views: dict[uuid.UUID, SourceView] = {}
    for batch in _chunks(due, BATCH_SIZE):
        facts_by_id = {
            facts.video_id: facts
            for facts in catalog.get_videos([video.source_video_id for video in batch])
        }
        # Inclui o canal de quem sumiu: a mediana dele muda sem esse vídeo.
        channels = {video.source_channel_id for video in batch if video.source_channel_id}
        for video in batch:
            view = views.get(video.source_id) or get_source_view(session, video.source_id)
            views[video.source_id] = view
            facts = facts_by_id.get(video.source_video_id)
            if facts is None:
                _mark_unavailable(video, moment)
                result.unavailable += 1
            else:
                _apply_refresh(video, view, facts, moment, result)
                result.refreshed += 1
        update_audience(session, channels, now=moment)
        session.commit()
    return result


def _mark_unavailable(video: SourceVideo, now: datetime) -> None:
    for column, value in PURGED_COLUMNS.items():
        setattr(video, column, value)
    video.metadata_purged_at = now
    video.unavailable_at = now


def _apply_refresh(
    video: SourceVideo,
    view: SourceView,
    facts: VideoFacts,
    now: datetime,
    result: RefreshResult,
) -> None:
    columns = _metadata_columns(facts, SourceCategory(view.source.category), now)
    for column, value in columns.items():
        setattr(video, column, value)

    # Reavalia só o que ainda não tem arquivo, e só com a fonte liberada: uma fonte bloqueada já
    # barra o vídeo no portão, e o estado do vídeo não deve ser reescrito por causa dela.
    current = VideoStatus(video.processing_status)
    if not view.decision.allowed or current not in {
        VideoStatus.AWAITING_ASSET,
        VideoStatus.REJECTED,
    }:
        return
    decision = _evaluate_license(
        view, facts.platform_license, licensed_content=facts.licensed_content
    )
    origin = origin_reason(facts) if decision.allowed else None
    columns = _permission_columns(view, decision)
    if origin is not None:
        columns["rejection_reason"] = origin.value
    for column, value in columns.items():
        setattr(video, column, value)
    accepted = decision.allowed and origin is None
    if current is VideoStatus.AWAITING_ASSET and not accepted:
        video.processing_status = advance(current, VideoStatus.REJECTED).value
        result.rejected += 1
    elif current is VideoStatus.REJECTED and accepted:
        video.processing_status = advance(
            current, VideoStatus.AUTHORIZED, VideoStatus.AWAITING_ASSET
        ).value
        result.reinstated += 1


def _create_discovery_job(
    session: Session, source_id: uuid.UUID, slot: str
) -> ProcessingJob | None:
    return jobs.create_job(
        session,
        job_type=DISCOVER_SOURCE_JOB,
        queue=QueueName.DEFAULT.value,
        idempotency_key=f"{DISCOVER_SOURCE_JOB}:{source_id}:{slot}",
        timeout_seconds=DISCOVER_TIMEOUT_SECONDS,
        max_attempts=DISCOVER_MAX_ATTEMPTS,
        entity_type="source",
        entity_id=str(source_id),
    )


def request_discovery(
    session: Session,
    source_id: uuid.UUID,
    *,
    actor_id: uuid.UUID,
    ip: str | None,
    now: datetime | None = None,
) -> ProcessingJob:
    """Busca pedida pelo painel. Confere o portão aqui também, para dar a resposta na hora."""
    moment = now or datetime.now(UTC)
    view = get_source_view(session, source_id)
    if not view.decision.allowed:
        raise ConflictError("Esta fonte não está liberada para uso.")
    if view.source.platform != SourcePlatform.YOUTUBE.value:
        raise ConflictError("A descoberta automática ainda só atende fontes do YouTube.")
    if jobs.has_active_job(session, DISCOVER_SOURCE_JOB, str(source_id)):
        raise ConflictError("Já existe uma busca em andamento para esta fonte.")
    minute = int(moment.timestamp() // 60)
    job = _create_discovery_job(session, source_id, f"manual:{minute}")
    if job is None:
        raise ConflictError("Uma busca acabou de ser feita. Aguarde um minuto.")
    record_audit(
        session,
        action="source.discovery_requested",
        actor_id=actor_id,
        entity_type="source",
        entity_id=source_id,
        after={"job_id": str(job.id)},
        ip=ip,
    )
    session.flush()
    return job


def _due_sources(session: Session, now: datetime) -> list[Source]:
    sources = session.scalars(
        select(Source).where(
            Source.archived_at.is_(None),
            Source.platform == SourcePlatform.YOUTUBE.value,
        )
    ).all()
    return [
        source
        for source in sources
        if source.last_polled_at is None
        or source.last_polled_at + timedelta(minutes=source.poll_interval_minutes) <= now
    ]


def dispatch_due_jobs(
    session: Session, *, youtube_key_configured: bool, now: datetime | None = None
) -> list[ProcessingJob]:
    """Um ciclo do agendador: encerra jobs travados e cria os devidos. Quem chama enfileira."""
    moment = now or datetime.now(UTC)
    jobs.reap_stale_jobs(session, now=moment)
    session.flush()

    can_call_api = youtube_key_configured and not quota_status(session, now=moment).exhausted
    created: list[ProcessingJob] = []
    if can_call_api:
        for source in _due_sources(session, moment):
            source_id = str(source.id)
            if jobs.has_active_job(session, DISCOVER_SOURCE_JOB, source_id):
                continue
            if not get_source_view(session, source.id).decision.allowed:
                continue
            # A vaga muda a cada intervalo: uma mensagem perdida só atrasa até a próxima.
            slot = int(moment.timestamp() // 60) // source.poll_interval_minutes
            job = _create_discovery_job(session, source.id, f"scheduled:{slot}")
            if job is not None:
                created.append(job)

    if _refresh_is_due(session, moment, can_call_api=can_call_api):
        hour = moment.strftime("%Y-%m-%dT%H")
        job = jobs.create_job(
            session,
            job_type=REFRESH_METADATA_JOB,
            queue=QueueName.DEFAULT.value,
            idempotency_key=f"{REFRESH_METADATA_JOB}:{hour}",
            timeout_seconds=REFRESH_TIMEOUT_SECONDS,
            max_attempts=DISCOVER_MAX_ATTEMPTS,
        )
        if job is not None:
            created.append(job)
    return created


def _refresh_is_due(session: Session, now: datetime, *, can_call_api: bool) -> bool:
    expired = session.scalar(
        select(SourceVideo.id)
        .where(
            _catalog_videos(),
            SourceVideo.metadata_refreshed_at <= _purge_cutoff(now),
            SourceVideo.metadata_purged_at.is_(None),
        )
        .limit(1)
    )
    if expired is not None:
        return True
    if not can_call_api:
        return False
    return session.scalar(_videos_due_query(now).limit(1)) is not None


class VideoOrder(StrEnum):
    RELEVANCE = "relevance"
    VIEWS = "views"
    OUTLIER = "outlier"
    RECENT = "recent"


VIDEO_ORDERING: dict[VideoOrder, UnaryExpression[Any]] = {
    VideoOrder.RELEVANCE: SourceVideo.relevance_score.desc().nulls_last(),
    VideoOrder.VIEWS: SourceVideo.view_count.desc().nulls_last(),
    # Acima da mediana do próprio canal: o sinal de demanda do radar (docs/adr/0008).
    VideoOrder.OUTLIER: SourceVideo.outlier_ratio.desc().nulls_last(),
    VideoOrder.RECENT: SourceVideo.published_at.desc().nulls_last(),
}


def list_videos(
    session: Session,
    *,
    source_id: uuid.UUID | None = None,
    status: VideoStatus | None = None,
    search: str | None = None,
    published_within_days: int | None = None,
    order: VideoOrder = VideoOrder.RELEVANCE,
    limit: int = 50,
    offset: int = 0,
    now: datetime | None = None,
) -> tuple[list[VideoView], int]:
    query = select(SourceVideo).order_by(
        VIDEO_ORDERING[order],
        SourceVideo.created_at.desc(),
        SourceVideo.id,
    )
    if published_within_days is not None:
        since = (now or datetime.now(UTC)) - timedelta(days=published_within_days)
        query = query.where(SourceVideo.published_at >= since)
    if source_id is not None:
        query = query.where(SourceVideo.source_id == source_id)
    if status is not None:
        query = query.where(SourceVideo.processing_status == status.value)
    if search:
        query = query.where(SourceVideo.title.icontains(search, autoescape=True))
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = session.scalars(query.limit(limit).offset(offset)).all()
    views: dict[uuid.UUID, SourceView] = {}
    items = []
    for video in rows:
        view = views.get(video.source_id) or get_source_view(session, video.source_id)
        views[video.source_id] = view
        items.append(VideoView(video=video, decision=decide_video(view, video)))
    return items, total


def get_video(session: Session, video_id: uuid.UUID) -> VideoView:
    video = session.get(SourceVideo, video_id)
    if video is None:
        raise NotFoundError("Vídeo não encontrado.")
    return VideoView(video=video, decision=check_video_usage(session, video_id))


def count_by_status(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(SourceVideo.processing_status, func.count()).group_by(SourceVideo.processing_status)
    ).all()
    return {row[0]: row[1] for row in rows}
