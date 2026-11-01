import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict

from clipforge_api.dependencies import Authenticated, DbSession
from clipforge_core.domain.enums import JobStatus
from clipforge_core.services import jobs as service

router = APIRouter()


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    job_type: str
    entity_type: str | None
    entity_id: str | None
    queue: str
    status: JobStatus
    attempt: int
    max_attempts: int
    error_type: str | None
    error_message: str | None
    result: dict[str, Any] | None
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None
    created_at: datetime


class JobListOut(BaseModel):
    items: list[JobOut]
    total: int


class JobLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    level: str
    message: str
    context: dict[str, Any] | None
    logged_at: datetime


@router.get("")
def list_jobs(
    _: Authenticated,
    db: DbSession,
    status: JobStatus | None = None,
    job_type: Annotated[str | None, Query(max_length=60)] = None,
    entity_id: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobListOut:
    items, total = service.list_jobs(
        db, status=status, job_type=job_type, entity_id=entity_id, limit=limit, offset=offset
    )
    return JobListOut(items=[JobOut.model_validate(item) for item in items], total=total)


@router.get("/{job_id}")
def get_job(job_id: uuid.UUID, _: Authenticated, db: DbSession) -> JobOut:
    return JobOut.model_validate(service.get_job(db, job_id))


@router.get("/{job_id}/logs")
def list_job_logs(job_id: uuid.UUID, _: Authenticated, db: DbSession) -> list[JobLogOut]:
    service.get_job(db, job_id)
    return [JobLogOut.model_validate(item) for item in service.list_job_logs(db, job_id)]
