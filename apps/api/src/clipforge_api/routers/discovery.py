import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel

from clipforge_api import checks
from clipforge_api.dependencies import Authenticated, DbSession
from clipforge_api.routers.sources import DecisionOut, decision_out
from clipforge_core.domain.enums import LicenseType, VideoStatus
from clipforge_core.services import discovery as service
from clipforge_core.services.discovery import VideoView
from clipforge_core.services.quota import quota_status

router = APIRouter()


class VideoOut(BaseModel):
    id: uuid.UUID
    source_id: uuid.UUID
    source_video_id: str
    source_url: str
    source_channel: str | None
    title: str | None
    published_at: datetime | None
    duration_seconds: int | None
    platform_license: str | None
    licensed_content: bool
    license_type: LicenseType
    processing_status: VideoStatus
    rejection_reason: str | None
    relevance_score: int | None
    relevance_breakdown: dict[str, Any] | None
    view_count: int | None
    outlier_ratio: float | None
    metadata_refreshed_at: datetime
    metadata_purged_at: datetime | None
    unavailable_at: datetime | None
    created_at: datetime
    decision: DecisionOut


class VideoListOut(BaseModel):
    items: list[VideoOut]
    total: int


class QuotaOut(BaseModel):
    day: date
    units: int
    calls: int
    budget: int
    exhausted: bool


class DiscoveryStatusOut(BaseModel):
    scheduler_up: bool
    # Só o worker conhece a chave; sem agendador no ar, não há como saber.
    youtube_key_configured: bool | None
    quota: QuotaOut
    videos_by_status: dict[str, int]


def _video_out(view: VideoView) -> VideoOut:
    video = view.video
    return VideoOut(
        id=video.id,
        source_id=video.source_id,
        source_video_id=video.source_video_id,
        source_url=video.source_url,
        source_channel=video.source_channel,
        title=video.title,
        published_at=video.published_at,
        duration_seconds=video.duration_seconds,
        platform_license=video.platform_license,
        licensed_content=video.licensed_content,
        license_type=LicenseType(video.license_type),
        processing_status=VideoStatus(video.processing_status),
        rejection_reason=video.rejection_reason,
        relevance_score=video.relevance_score,
        relevance_breakdown=video.relevance_breakdown,
        view_count=video.view_count,
        outlier_ratio=video.outlier_ratio,
        metadata_refreshed_at=video.metadata_refreshed_at,
        metadata_purged_at=video.metadata_purged_at,
        unavailable_at=video.unavailable_at,
        created_at=video.created_at,
        decision=decision_out(view.decision),
    )


@router.get("/videos")
def list_videos(
    _: Authenticated,
    db: DbSession,
    source_id: uuid.UUID | None = None,
    status: VideoStatus | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    published_within_days: Annotated[int | None, Query(ge=1, le=3650)] = None,
    order: service.VideoOrder = service.VideoOrder.RELEVANCE,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> VideoListOut:
    views, total = service.list_videos(
        db,
        source_id=source_id,
        status=status,
        search=q,
        published_within_days=published_within_days,
        order=order,
        limit=limit,
        offset=offset,
    )
    return VideoListOut(items=[_video_out(view) for view in views], total=total)


@router.get("/videos/{video_id}")
def get_video(video_id: uuid.UUID, _: Authenticated, db: DbSession) -> VideoOut:
    return _video_out(service.get_video(db, video_id))


@router.get("/status")
def discovery_status(_: Authenticated, db: DbSession) -> DiscoveryStatusOut:
    tick = checks.read_scheduler_tick()
    quota = quota_status(db, now=datetime.now(UTC))
    return DiscoveryStatusOut(
        scheduler_up=tick is not None,
        youtube_key_configured=tick.youtube_key_configured if tick else None,
        quota=QuotaOut(
            day=quota.day,
            units=quota.units,
            calls=quota.calls,
            budget=quota.budget,
            exhausted=quota.exhausted,
        ),
        videos_by_status=service.count_by_status(db),
    )
