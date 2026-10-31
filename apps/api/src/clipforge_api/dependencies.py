"""Banco, autenticação, papéis e proteção contra CSRF."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from clipforge_api.auth import service
from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.enums import UserRole
from clipforge_core.models import User

SESSION_COOKIE = "clipforge_session"
CSRF_HEADER = "x-csrf-token"


def get_db() -> Iterator[Session]:
    with get_session_factory()() as session:
        yield session


DbSession = Annotated[Session, Depends(get_db)]


@dataclass(frozen=True)
class AuthContext:
    user: User
    session_token: str


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def assert_same_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin is not None and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Origem não permitida.")


def authenticated(request: Request, db: DbSession) -> AuthContext:
    token = request.cookies.get(SESSION_COOKIE)
    user = service.resolve_session(db, token) if token else None
    if token is None or user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão inválida ou expirada.")
    return AuthContext(user=user, session_token=token)


Authenticated = Annotated[AuthContext, Depends(authenticated)]


def writer(request: Request, context: Authenticated) -> AuthContext:
    assert_same_origin(request)
    if not service.is_valid_csrf(context.session_token, request.headers.get(CSRF_HEADER)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Token CSRF inválido.")
    return context


Writer = Annotated[AuthContext, Depends(writer)]


def _require_admin(context: AuthContext) -> AuthContext:
    if context.user.role != UserRole.ADMIN.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Requer perfil de administrador.")
    return context


def admin_reader(context: Authenticated) -> AuthContext:
    return _require_admin(context)


def admin_writer(context: Writer) -> AuthContext:
    return _require_admin(context)


AdminReader = Annotated[AuthContext, Depends(admin_reader)]
AdminWriter = Annotated[AuthContext, Depends(admin_writer)]
