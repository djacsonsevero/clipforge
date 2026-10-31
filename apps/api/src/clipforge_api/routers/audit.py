import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from clipforge_api.dependencies import AdminReader, DbSession
from clipforge_core.models import AuditEvent, User

router = APIRouter()


class AuditEventOut(BaseModel):
    id: int
    action: str
    actor_id: uuid.UUID | None
    actor_email: str | None
    entity_type: str | None
    entity_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    ip: str | None
    created_at: datetime


class AuditListOut(BaseModel):
    items: list[AuditEventOut]
    total: int


@router.get("")
def list_audit_events(
    _: AdminReader,
    db: DbSession,
    action: Annotated[str | None, Query(max_length=60)] = None,
    entity_id: Annotated[str | None, Query(max_length=64)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditListOut:
    query = select(AuditEvent, User.email).outerjoin(User, User.id == AuditEvent.actor_id)
    if action:
        query = query.where(AuditEvent.action == action)
    if entity_id:
        query = query.where(AuditEvent.entity_id == entity_id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(query.order_by(AuditEvent.id.desc()).limit(limit).offset(offset)).all()
    items = [
        AuditEventOut(
            id=event.id,
            action=event.action,
            actor_id=event.actor_id,
            actor_email=email,
            entity_type=event.entity_type,
            entity_id=event.entity_id,
            before=event.before,
            after=event.after,
            ip=event.ip,
            created_at=event.created_at,
        )
        for event, email in rows
    ]
    return AuditListOut(items=items, total=total)
