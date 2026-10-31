import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from clipforge_api.auth import service, throttle
from clipforge_api.config import get_api_settings
from clipforge_api.dependencies import (
    SESSION_COOKIE,
    Authenticated,
    DbSession,
    Writer,
    assert_same_origin,
    client_ip,
)
from clipforge_core.services.audit import record_audit

router = APIRouter()


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    role: str
    is_active: bool
    last_login_at: datetime | None


class SessionOut(BaseModel):
    user: UserOut
    csrf_token: str


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(max_length=1024)


INVALID_CREDENTIALS = "E-mail ou senha incorretos."


@router.post("/login")
def login(payload: LoginIn, request: Request, response: Response, db: DbSession) -> SessionOut:
    assert_same_origin(request)
    ip = client_ip(request)
    if throttle.is_locked(payload.email):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Muitas tentativas. Aguarde alguns minutos.",
        )

    user = service.authenticate(db, payload.email, payload.password)
    if user is None:
        throttle.register_failure(payload.email)
        record_audit(
            db,
            action="auth.login_failed",
            actor_id=None,
            after={"email": service.normalize_email(payload.email)},
            ip=ip,
        )
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID_CREDENTIALS)

    throttle.reset(payload.email)
    token = service.create_session(db, user)
    record_audit(db, action="auth.login", actor_id=user.id, ip=ip)
    db.commit()

    settings = get_api_settings()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return SessionOut(user=UserOut.model_validate(user), csrf_token=service.csrf_token_for(token))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(context: Writer, request: Request, response: Response, db: DbSession) -> None:
    service.delete_session(db, context.session_token)
    record_audit(db, action="auth.logout", actor_id=context.user.id, ip=client_ip(request))
    db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me")
def me(context: Authenticated) -> SessionOut:
    return SessionOut(
        user=UserOut.model_validate(context.user),
        csrf_token=service.csrf_token_for(context.session_token),
    )


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: ChangePasswordIn, context: Writer, request: Request, db: DbSession
) -> None:
    service.change_password(
        db,
        context.user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        keep_token=context.session_token,
        ip=client_ip(request),
    )
    db.commit()
