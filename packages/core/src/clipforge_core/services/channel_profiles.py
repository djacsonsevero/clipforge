"""Perfis de canal: o nicho, o tom e o estilo que a seleção de cortes segue."""

import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from clipforge_core.domain.enums import EditingPreset, ThumbnailTemplate
from clipforge_core.models import ChannelProfile, Source
from clipforge_core.services.audit import record_audit
from clipforge_core.services.errors import ConflictError, NotFoundError

DUPLICATE_NAME_MESSAGE = "Já existe um perfil com este nome."


@dataclass
class ProfileFields:
    name: str
    niche: str
    audience: str | None = None
    tone: str | None = None
    language: str = "pt-BR"
    editing_preset: EditingPreset = EditingPreset.CLEAN
    thumbnail_template: ThumbnailTemplate = ThumbnailTemplate.A
    glossary: list[str] = field(default_factory=list)
    avoid_topics: list[str] = field(default_factory=list)
    call_to_action: str | None = None
    posting_times: list[str] = field(default_factory=list)
    is_default: bool = False


def _snapshot(profile: ChannelProfile) -> dict[str, Any]:
    return {
        "name": profile.name,
        "niche": profile.niche,
        "audience": profile.audience,
        "tone": profile.tone,
        "language": profile.language,
        "editing_preset": profile.editing_preset,
        "thumbnail_template": profile.thumbnail_template,
        "glossary": list(profile.glossary),
        "avoid_topics": list(profile.avoid_topics),
        "call_to_action": profile.call_to_action,
        "posting_times": list(profile.posting_times),
        "is_default": profile.is_default,
    }


def _apply(profile: ChannelProfile, fields: ProfileFields) -> None:
    values = asdict(fields)
    values["editing_preset"] = fields.editing_preset.value
    values["thumbnail_template"] = fields.thumbnail_template.value
    for name, value in values.items():
        setattr(profile, name, value)


def _clear_other_defaults(session: Session, keep: uuid.UUID | None) -> None:
    query = update(ChannelProfile).where(ChannelProfile.is_default)
    if keep is not None:
        query = query.where(ChannelProfile.id != keep)
    session.execute(query.values(is_default=False))


def _flush(session: Session) -> None:
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError as exc:
        raise ConflictError(DUPLICATE_NAME_MESSAGE) from exc


def list_profiles(session: Session) -> list[ChannelProfile]:
    return list(
        session.scalars(
            select(ChannelProfile).order_by(ChannelProfile.is_default.desc(), ChannelProfile.name)
        )
    )


def get_profile(session: Session, profile_id: uuid.UUID) -> ChannelProfile:
    profile = session.get(ChannelProfile, profile_id)
    if profile is None:
        raise NotFoundError("Perfil de canal não encontrado.")
    return profile


def create_profile(
    session: Session, fields: ProfileFields, *, actor_id: uuid.UUID, ip: str | None
) -> ChannelProfile:
    if fields.is_default:
        _clear_other_defaults(session, keep=None)
    profile = ChannelProfile(id=uuid.uuid4(), created_by=actor_id)
    _apply(profile, fields)
    session.add(profile)
    _flush(session)
    record_audit(
        session,
        action="channel_profile.created",
        actor_id=actor_id,
        entity_type="channel_profile",
        entity_id=profile.id,
        after=_snapshot(profile),
        ip=ip,
    )
    return profile


def update_profile(
    session: Session,
    profile_id: uuid.UUID,
    fields: ProfileFields,
    *,
    actor_id: uuid.UUID,
    ip: str | None,
) -> ChannelProfile:
    profile = get_profile(session, profile_id)
    before = _snapshot(profile)
    if fields.is_default:
        _clear_other_defaults(session, keep=profile.id)
    _apply(profile, fields)
    _flush(session)
    record_audit(
        session,
        action="channel_profile.updated",
        actor_id=actor_id,
        entity_type="channel_profile",
        entity_id=profile.id,
        before=before,
        after=_snapshot(profile),
        ip=ip,
    )
    return profile


def ensure_exists(session: Session, profile_id: uuid.UUID | None) -> None:
    if profile_id is not None and session.get(ChannelProfile, profile_id) is None:
        raise NotFoundError("Perfil de canal não encontrado.")


def profile_for_source(session: Session, source_id: uuid.UUID) -> ChannelProfile | None:
    """O perfil da fonte; sem ele, o padrão; sem padrão, nenhum."""
    source = session.get(Source, source_id)
    if source is not None and source.channel_profile_id is not None:
        profile = session.get(ChannelProfile, source.channel_profile_id)
        if profile is not None:
            return profile
    return session.scalar(select(ChannelProfile).where(ChannelProfile.is_default))
