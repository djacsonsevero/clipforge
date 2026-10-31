import uuid

from fastapi import APIRouter, Request, status
from pydantic import BaseModel, Field

from clipforge_api.auth import service
from clipforge_api.dependencies import AdminReader, AdminWriter, DbSession, client_ip
from clipforge_api.routers.auth import UserOut
from clipforge_core.domain.enums import UserRole

router = APIRouter()


class UserCreateIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    password: str = Field(max_length=1024)
    role: UserRole = UserRole.REVIEWER


class UserUpdateIn(BaseModel):
    role: UserRole | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, max_length=1024)


@router.get("")
def list_users(_: AdminReader, db: DbSession) -> list[UserOut]:
    return [UserOut.model_validate(user) for user in service.list_users(db)]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreateIn, context: AdminWriter, request: Request, db: DbSession
) -> UserOut:
    user = service.create_user(
        db,
        email=payload.email,
        password=payload.password,
        role=payload.role,
        actor_id=context.user.id,
        ip=client_ip(request),
    )
    db.commit()
    return UserOut.model_validate(user)


@router.patch("/{user_id}")
def update_user(
    user_id: uuid.UUID,
    payload: UserUpdateIn,
    context: AdminWriter,
    request: Request,
    db: DbSession,
) -> UserOut:
    user = service.update_user(
        db,
        user_id,
        role=payload.role,
        is_active=payload.is_active,
        password=payload.password,
        actor_id=context.user.id,
        ip=client_ip(request),
    )
    db.commit()
    return UserOut.model_validate(user)
