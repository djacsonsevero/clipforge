"""Regras de cadastro de fontes e o ponto de entrada do portão de permissão."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import ColumnElement, and_, case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from clipforge_core.domain.enums import (
    LicenseType,
    PermissionStatus,
    SourceCategory,
    SourcePlatform,
)
from clipforge_core.domain.origin import looks_like_cut_channel
from clipforge_core.domain.permissions import (
    LICENSE_RULES,
    PermissionDecision,
    PermissionFacts,
    evaluate_permission,
)
from clipforge_core.models import Source, SourcePermission
from clipforge_core.services.audit import record_audit
from clipforge_core.services.channel_profiles import ensure_exists as ensure_profile_exists
from clipforge_core.services.errors import ConflictError, InvalidInputError, NotFoundError

# Sem cadastro de canais até a Fase 11, assume-se o caso mais restritivo.
ASSUME_CHANNEL_MONETIZED = True

PLATFORM_BY_HOST = {
    "youtube.com": SourcePlatform.YOUTUBE,
    "youtu.be": SourcePlatform.YOUTUBE,
    "archive.org": SourcePlatform.INTERNET_ARCHIVE,
    "commons.wikimedia.org": SourcePlatform.WIKIMEDIA_COMMONS,
}

DUPLICATE_URL_MESSAGE = "Já existe uma fonte ativa com esta URL."


@dataclass(frozen=True)
class SourceView:
    source: Source
    permission: SourcePermission | None
    decision: PermissionDecision


@dataclass(frozen=True)
class SourceFields:
    name: str
    url: str
    channel_name: str | None
    category: SourceCategory
    language: str
    poll_interval_minutes: int
    notes: str | None
    channel_profile_id: uuid.UUID | None = None


@dataclass(frozen=True)
class PermissionInput:
    status: PermissionStatus
    license_type: LicenseType
    permission_reference: str | None = None
    granted_by: str | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    allows_commercial_use: bool = False
    allows_derivatives: bool = False
    requires_attribution: bool = True
    share_alike_accepted: bool = False
    notes: str | None = None


def detect_platform(url: str) -> SourcePlatform:
    host = (urlsplit(url).hostname or "").lower()
    for known, platform in PLATFORM_BY_HOST.items():
        if host == known or host.endswith(f".{known}"):
            return platform
    return SourcePlatform.OTHER


def to_facts(permission: SourcePermission | None) -> PermissionFacts | None:
    if permission is None:
        return None
    return PermissionFacts(
        status=PermissionStatus(permission.status),
        license_type=LicenseType(permission.license_type),
        valid_from=permission.valid_from,
        valid_until=permission.valid_until,
        allows_commercial_use=permission.allows_commercial_use,
        allows_derivatives=permission.allows_derivatives,
        requires_attribution=permission.requires_attribution,
        share_alike_accepted=permission.share_alike_accepted,
    )


def _decide(source: Source, permission: SourcePermission | None, now: datetime) -> SourceView:
    decision = evaluate_permission(
        to_facts(permission),
        channel_is_monetized=ASSUME_CHANNEL_MONETIZED,
        now=now,
        source_archived=source.archived_at is not None,
    )
    return SourceView(source=source, permission=permission, decision=decision)


def _latest_permission_ids() -> Any:
    return (
        select(func.max(SourcePermission.id).label("id"))
        .group_by(SourcePermission.source_id)
        .subquery()
    )


def _effective_status_sql(now: datetime) -> ColumnElement[str]:
    """Mesma regra de domain.permissions.effective_status, para filtrar no banco."""
    return case(
        (
            and_(
                SourcePermission.status == PermissionStatus.AUTHORIZED.value,
                SourcePermission.valid_until.is_not(None),
                SourcePermission.valid_until <= now,
            ),
            PermissionStatus.EXPIRED.value,
        ),
        (SourcePermission.status.is_(None), PermissionStatus.UNKNOWN.value),
        else_=SourcePermission.status,
    )


def list_sources(
    session: Session,
    *,
    status: PermissionStatus | None = None,
    category: SourceCategory | None = None,
    search: str | None = None,
    include_archived: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[SourceView], int]:
    now = datetime.now(UTC)
    latest = _latest_permission_ids()
    query = (
        select(Source, SourcePermission)
        .outerjoin(
            SourcePermission,
            and_(
                SourcePermission.source_id == Source.id,
                SourcePermission.id.in_(select(latest.c.id)),
            ),
        )
        .order_by(Source.created_at.desc(), Source.id)
    )
    if not include_archived:
        query = query.where(Source.archived_at.is_(None))
    if status is not None:
        query = query.where(_effective_status_sql(now) == status.value)
    if category is not None:
        query = query.where(Source.category == category.value)
    if search:
        query = query.where(Source.name.icontains(search, autoescape=True))

    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = session.execute(query.limit(limit).offset(offset)).all()
    return [_decide(source, permission, now) for source, permission in rows], total


def get_source_view(session: Session, source_id: uuid.UUID) -> SourceView:
    source = session.get(Source, source_id)
    if source is None:
        raise NotFoundError("Fonte não encontrada.")
    return _decide(source, _latest_permission(session, source_id), datetime.now(UTC))


def _latest_permission(session: Session, source_id: uuid.UUID) -> SourcePermission | None:
    return session.scalar(
        select(SourcePermission)
        .where(SourcePermission.source_id == source_id)
        .order_by(SourcePermission.id.desc())
        .limit(1)
    )


def check_source_usage(session: Session, source_id: uuid.UUID) -> PermissionDecision:
    """O portão: toda etapa que usa o material de uma fonte precisa passar por aqui."""
    return get_source_view(session, source_id).decision


def list_permissions(session: Session, source_id: uuid.UUID) -> list[SourcePermission]:
    get_source_view(session, source_id)
    return list(
        session.scalars(
            select(SourcePermission)
            .where(SourcePermission.source_id == source_id)
            .order_by(SourcePermission.id.desc())
        )
    )


def _fields_snapshot(source: Source) -> dict[str, Any]:
    return {
        "name": source.name,
        "url": source.url,
        "channel_name": source.channel_name,
        "category": source.category,
        "language": source.language,
        "poll_interval_minutes": source.poll_interval_minutes,
        "notes": source.notes,
        "channel_profile_id": str(source.channel_profile_id) if source.channel_profile_id else None,
    }


CUT_CHANNEL_MESSAGE = (
    "Isto parece um canal de cortes. Cadastre o canal original do podcast ou do programa: "
    "os cortes saem só de episódios completos."
)


def ensure_original_channel(fields: SourceFields) -> None:
    """Canal de cortes nunca é fonte (docs/adr/0010)."""
    if looks_like_cut_channel(fields.name, fields.channel_name, fields.url):
        raise InvalidInputError(CUT_CHANNEL_MESSAGE)


def create_source(
    session: Session, fields: SourceFields, *, actor_id: uuid.UUID, ip: str | None
) -> SourceView:
    """Toda fonte nasce PENDING: autorizar é um ato separado, com fundamento registrado."""
    ensure_original_channel(fields)
    ensure_profile_exists(session, fields.channel_profile_id)
    source = Source(
        id=uuid.uuid4(),
        name=fields.name,
        url=fields.url,
        platform=detect_platform(fields.url).value,
        channel_name=fields.channel_name,
        category=fields.category.value,
        language=fields.language,
        poll_interval_minutes=fields.poll_interval_minutes,
        notes=fields.notes,
        channel_profile_id=fields.channel_profile_id,
        created_by=actor_id,
    )
    session.add(source)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError(DUPLICATE_URL_MESSAGE) from exc
    record_audit(
        session,
        action="source.created",
        actor_id=actor_id,
        entity_type="source",
        entity_id=source.id,
        after=_fields_snapshot(source),
        ip=ip,
    )
    record_permission(
        session,
        source.id,
        PermissionInput(status=PermissionStatus.PENDING, license_type=LicenseType.UNKNOWN),
        actor_id=actor_id,
        ip=ip,
    )
    return get_source_view(session, source.id)


def update_source(
    session: Session,
    source_id: uuid.UUID,
    fields: SourceFields,
    *,
    actor_id: uuid.UUID,
    ip: str | None,
) -> SourceView:
    source = _active_source(session, source_id)
    ensure_original_channel(fields)
    ensure_profile_exists(session, fields.channel_profile_id)
    before = _fields_snapshot(source)
    url_changed = fields.url != source.url
    source.name = fields.name
    source.url = fields.url
    source.platform = detect_platform(fields.url).value
    source.channel_name = fields.channel_name
    source.category = fields.category.value
    source.language = fields.language
    source.poll_interval_minutes = fields.poll_interval_minutes
    source.notes = fields.notes
    source.channel_profile_id = fields.channel_profile_id
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError(DUPLICATE_URL_MESSAGE) from exc
    record_audit(
        session,
        action="source.updated",
        actor_id=actor_id,
        entity_type="source",
        entity_id=source.id,
        before=before,
        after=_fields_snapshot(source),
        ip=ip,
    )
    # A autorização foi dada para aquela URL: apontar para outro canal não pode herdá-la.
    if url_changed:
        record_permission(
            session,
            source.id,
            PermissionInput(
                status=PermissionStatus.PENDING,
                license_type=LicenseType.UNKNOWN,
                notes="URL da fonte alterada; a autorização anterior deixou de valer.",
            ),
            actor_id=actor_id,
            ip=ip,
        )
    return get_source_view(session, source.id)


def archive_source(
    session: Session, source_id: uuid.UUID, *, actor_id: uuid.UUID, ip: str | None
) -> None:
    """Arquiva em vez de apagar, para preservar o rastro de origem."""
    source = _active_source(session, source_id)
    source.archived_at = datetime.now(UTC)
    record_audit(
        session,
        action="source.archived",
        actor_id=actor_id,
        entity_type="source",
        entity_id=source.id,
        ip=ip,
    )
    session.flush()


def record_permission(
    session: Session,
    source_id: uuid.UUID,
    data: PermissionInput,
    *,
    actor_id: uuid.UUID,
    ip: str | None,
) -> SourcePermission:
    _active_source(session, source_id)
    reference = (data.permission_reference or "").strip() or None

    if data.status is PermissionStatus.AUTHORIZED:
        if reference is None:
            raise InvalidInputError("Autorizar exige uma referência da permissão.")
        if not LICENSE_RULES[data.license_type].usable:
            raise InvalidInputError("Esta licença não autoriza a reutilização.")
    if data.valid_from and data.valid_until and data.valid_until <= data.valid_from:
        raise InvalidInputError("O fim da validade precisa ser posterior ao início.")

    # Só uma permissão explícita tem termos próprios; nas demais, valem os termos da licença.
    rule = LICENSE_RULES[data.license_type]
    explicit = data.license_type is LicenseType.EXPLICIT_PERMISSION
    permission = SourcePermission(
        source_id=source_id,
        status=data.status.value,
        license_type=data.license_type.value,
        permission_reference=reference,
        granted_by=data.granted_by,
        valid_from=data.valid_from,
        valid_until=data.valid_until,
        allows_commercial_use=data.allows_commercial_use if explicit else rule.commercial,
        allows_derivatives=data.allows_derivatives if explicit else rule.derivatives,
        requires_attribution=data.requires_attribution if explicit else rule.attribution,
        share_alike_accepted=data.share_alike_accepted and rule.share_alike,
        notes=data.notes,
        recorded_by=actor_id,
    )
    session.add(permission)
    session.flush()
    record_audit(
        session,
        action="source.permission_recorded",
        actor_id=actor_id,
        entity_type="source",
        entity_id=source_id,
        after={
            "permission_id": permission.id,
            "status": permission.status,
            "license_type": permission.license_type,
            "permission_reference": permission.permission_reference,
            "valid_until": permission.valid_until.isoformat() if permission.valid_until else None,
        },
        ip=ip,
    )
    return permission


def _active_source(session: Session, source_id: uuid.UUID) -> Source:
    source = session.get(Source, source_id)
    if source is None:
        raise NotFoundError("Fonte não encontrada.")
    if source.archived_at is not None:
        raise ConflictError("Esta fonte está arquivada.")
    return source
