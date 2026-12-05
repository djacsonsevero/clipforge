import re
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl

from clipforge_api.dependencies import AdminWriter, Authenticated, DbSession, client_ip
from clipforge_core.domain.enums import LicenseType, PermissionStatus, SourceCategory
from clipforge_core.domain.permissions import DenialReason, PermissionDecision
from clipforge_core.models import SourcePermission
from clipforge_core.services import discovery, jobs, media
from clipforge_core.services import sources as service
from clipforge_core.services.sources import SourceView

router = APIRouter()

LANGUAGE_PATTERN = re.compile(r"^[a-z]{2,3}(-[A-Z]{2})?$")


class SourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    url: HttpUrl
    channel_name: str | None = Field(default=None, max_length=200)
    category: SourceCategory
    language: str = Field(default="pt-BR", pattern=LANGUAGE_PATTERN.pattern)
    poll_interval_minutes: int = Field(default=360, ge=15, le=10080)
    notes: str | None = Field(default=None, max_length=5000)
    channel_profile_id: uuid.UUID | None = None

    def to_fields(self) -> service.SourceFields:
        return service.SourceFields(
            name=self.name.strip(),
            url=str(self.url).rstrip("/"),
            channel_name=self.channel_name,
            category=self.category,
            language=self.language,
            poll_interval_minutes=self.poll_interval_minutes,
            notes=self.notes,
            channel_profile_id=self.channel_profile_id,
        )


class PermissionIn(BaseModel):
    status: PermissionStatus
    license_type: LicenseType
    permission_reference: str | None = Field(default=None, max_length=5000)
    granted_by: str | None = Field(default=None, max_length=200)
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None
    allows_commercial_use: bool = False
    allows_derivatives: bool = False
    requires_attribution: bool = True
    share_alike_accepted: bool = False
    notes: str | None = Field(default=None, max_length=5000)


class PermissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: PermissionStatus
    license_type: LicenseType
    permission_reference: str | None
    granted_by: str | None
    valid_from: datetime | None
    valid_until: datetime | None
    allows_commercial_use: bool
    allows_derivatives: bool
    requires_attribution: bool
    share_alike_accepted: bool
    notes: str | None
    created_at: datetime


class DecisionOut(BaseModel):
    allowed: bool
    effective_status: PermissionStatus
    reason: DenialReason | None
    requires_attribution: bool
    requires_share_alike: bool


class SourceOut(BaseModel):
    id: uuid.UUID
    name: str
    url: str
    platform: str
    channel_name: str | None
    category: SourceCategory
    language: str
    poll_interval_minutes: int
    notes: str | None
    channel_profile_id: uuid.UUID | None
    last_polled_at: datetime | None
    archived_at: datetime | None
    created_at: datetime
    permission: PermissionOut | None
    decision: DecisionOut


class SourceListOut(BaseModel):
    items: list[SourceOut]
    total: int


class DiscoveryJobOut(BaseModel):
    job_id: uuid.UUID


class ManualVideoIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)


class ManualVideoOut(BaseModel):
    id: uuid.UUID


def decision_out(decision: PermissionDecision) -> DecisionOut:
    return DecisionOut(
        allowed=decision.allowed,
        effective_status=decision.effective_status,
        reason=decision.reason,
        requires_attribution=decision.requires_attribution,
        requires_share_alike=decision.requires_share_alike,
    )


def _to_out(view: SourceView) -> SourceOut:
    source = view.source
    return SourceOut(
        id=source.id,
        name=source.name,
        url=source.url,
        platform=source.platform,
        channel_name=source.channel_name,
        category=SourceCategory(source.category),
        language=source.language,
        poll_interval_minutes=source.poll_interval_minutes,
        notes=source.notes,
        channel_profile_id=source.channel_profile_id,
        last_polled_at=source.last_polled_at,
        archived_at=source.archived_at,
        created_at=source.created_at,
        permission=PermissionOut.model_validate(view.permission) if view.permission else None,
        decision=decision_out(view.decision),
    )


def _permission_out(permission: SourcePermission) -> PermissionOut:
    return PermissionOut.model_validate(permission)


@router.get("")
def list_sources(
    _: Authenticated,
    db: DbSession,
    status_filter: Annotated[PermissionStatus | None, Query(alias="status")] = None,
    category: SourceCategory | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SourceListOut:
    views, total = service.list_sources(
        db, status=status_filter, category=category, search=q, limit=limit, offset=offset
    )
    return SourceListOut(items=[_to_out(view) for view in views], total=total)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_source(
    payload: SourceIn, context: AdminWriter, request: Request, db: DbSession
) -> SourceOut:
    view = service.create_source(
        db, payload.to_fields(), actor_id=context.user.id, ip=client_ip(request)
    )
    db.commit()
    return _to_out(view)


@router.get("/{source_id}")
def get_source(source_id: uuid.UUID, _: Authenticated, db: DbSession) -> SourceOut:
    return _to_out(service.get_source_view(db, source_id))


@router.put("/{source_id}")
def update_source(
    source_id: uuid.UUID,
    payload: SourceIn,
    context: AdminWriter,
    request: Request,
    db: DbSession,
) -> SourceOut:
    view = service.update_source(
        db, source_id, payload.to_fields(), actor_id=context.user.id, ip=client_ip(request)
    )
    db.commit()
    return _to_out(view)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_source(
    source_id: uuid.UUID, context: AdminWriter, request: Request, db: DbSession
) -> None:
    service.archive_source(db, source_id, actor_id=context.user.id, ip=client_ip(request))
    db.commit()


@router.get("/{source_id}/permissions")
def list_permissions(source_id: uuid.UUID, _: Authenticated, db: DbSession) -> list[PermissionOut]:
    return [_permission_out(item) for item in service.list_permissions(db, source_id)]


@router.post("/{source_id}/permissions", status_code=status.HTTP_201_CREATED)
def record_permission(
    source_id: uuid.UUID,
    payload: PermissionIn,
    context: AdminWriter,
    request: Request,
    db: DbSession,
) -> SourceOut:
    service.record_permission(
        db,
        source_id,
        service.PermissionInput(**payload.model_dump()),
        actor_id=context.user.id,
        ip=client_ip(request),
    )
    db.commit()
    db.expire_all()
    return _to_out(service.get_source_view(db, source_id))


@router.post("/{source_id}/discover", status_code=status.HTTP_202_ACCEPTED)
def discover_now(
    source_id: uuid.UUID, context: AdminWriter, request: Request, db: DbSession
) -> DiscoveryJobOut:
    job = discovery.request_discovery(
        db, source_id, actor_id=context.user.id, ip=client_ip(request)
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
    return DiscoveryJobOut(job_id=job.id)


@router.post("/{source_id}/videos", status_code=status.HTTP_201_CREATED)
def create_manual_video(
    source_id: uuid.UUID,
    payload: ManualVideoIn,
    context: AdminWriter,
    request: Request,
    db: DbSession,
) -> ManualVideoOut:
    video = media.create_manual_video(
        db, source_id, payload.title.strip(), actor_id=context.user.id, ip=client_ip(request)
    )
    db.commit()
    return ManualVideoOut(id=video.id)
