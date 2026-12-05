import re
import uuid
from datetime import datetime

from fastapi import APIRouter, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

from clipforge_api.dependencies import AdminWriter, Authenticated, DbSession, client_ip
from clipforge_core.domain.enums import EditingPreset, ThumbnailTemplate
from clipforge_core.services import channel_profiles as service

router = APIRouter()

LANGUAGE_PATTERN = re.compile(r"^[a-z]{2,3}(-[A-Z]{2})?$")
POSTING_TIME_PATTERN = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_LIST_ITEMS = 50
MAX_ITEM_LENGTH = 120


def _clean_list(items: list[str]) -> list[str]:
    """Sem vazios nem repetidos, na ordem em que vieram."""
    seen: dict[str, None] = {}
    for item in items:
        value = item.strip()
        if value:
            seen.setdefault(value, None)
    return list(seen)


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    niche: str = Field(min_length=1, max_length=500)
    audience: str | None = Field(default=None, max_length=1000)
    tone: str | None = Field(default=None, max_length=500)
    language: str = Field(default="pt-BR", pattern=LANGUAGE_PATTERN.pattern)
    editing_preset: EditingPreset = EditingPreset.CLEAN
    thumbnail_template: ThumbnailTemplate = ThumbnailTemplate.A
    glossary: list[str] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)
    avoid_topics: list[str] = Field(default_factory=list, max_length=MAX_LIST_ITEMS)
    call_to_action: str | None = Field(default=None, max_length=300)
    posting_times: list[str] = Field(default_factory=list, max_length=24)
    is_default: bool = False

    @field_validator("glossary", "avoid_topics")
    @classmethod
    def _short_items(cls, items: list[str]) -> list[str]:
        if any(len(item) > MAX_ITEM_LENGTH for item in items):
            raise ValueError(f"Cada item tem no máximo {MAX_ITEM_LENGTH} caracteres.")
        return _clean_list(items)

    @field_validator("posting_times")
    @classmethod
    def _valid_times(cls, items: list[str]) -> list[str]:
        cleaned = _clean_list(items)
        if any(not POSTING_TIME_PATTERN.match(item) for item in cleaned):
            raise ValueError("Use horários no formato HH:MM.")
        return sorted(cleaned)

    def to_fields(self) -> service.ProfileFields:
        return service.ProfileFields(
            name=self.name.strip(),
            niche=self.niche.strip(),
            audience=self.audience,
            tone=self.tone,
            language=self.language,
            editing_preset=self.editing_preset,
            thumbnail_template=self.thumbnail_template,
            glossary=self.glossary,
            avoid_topics=self.avoid_topics,
            call_to_action=self.call_to_action,
            posting_times=self.posting_times,
            is_default=self.is_default,
        )


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    niche: str
    audience: str | None
    tone: str | None
    language: str
    editing_preset: EditingPreset
    thumbnail_template: ThumbnailTemplate
    glossary: list[str]
    avoid_topics: list[str]
    call_to_action: str | None
    posting_times: list[str]
    is_default: bool
    created_at: datetime
    updated_at: datetime


@router.get("")
def list_profiles(_: Authenticated, db: DbSession) -> list[ProfileOut]:
    return [ProfileOut.model_validate(item) for item in service.list_profiles(db)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_profile(
    payload: ProfileIn, context: AdminWriter, request: Request, db: DbSession
) -> ProfileOut:
    profile = service.create_profile(
        db, payload.to_fields(), actor_id=context.user.id, ip=client_ip(request)
    )
    db.commit()
    db.refresh(profile)
    return ProfileOut.model_validate(profile)


@router.get("/{profile_id}")
def get_profile(profile_id: uuid.UUID, _: Authenticated, db: DbSession) -> ProfileOut:
    return ProfileOut.model_validate(service.get_profile(db, profile_id))


@router.put("/{profile_id}")
def update_profile(
    profile_id: uuid.UUID,
    payload: ProfileIn,
    context: AdminWriter,
    request: Request,
    db: DbSession,
) -> ProfileOut:
    profile = service.update_profile(
        db, profile_id, payload.to_fields(), actor_id=context.user.id, ip=client_ip(request)
    )
    db.commit()
    db.refresh(profile)
    return ProfileOut.model_validate(profile)
