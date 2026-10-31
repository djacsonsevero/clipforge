import uuid
from typing import Any

from sqlalchemy.orm import Session

from clipforge_core.models import AuditEvent


def record_audit(
    session: Session,
    *,
    action: str,
    actor_id: uuid.UUID | None,
    entity_type: str | None = None,
    entity_id: str | uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    """Entra na mesma transação da alteração: ou as duas são gravadas, ou nenhuma."""
    session.add(
        AuditEvent(
            action=action,
            actor_id=actor_id,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            before=before,
            after=after,
            ip=ip,
        )
    )
