"""Senhas, sessões e usuários."""

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import structlog
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from clipforge_api.config import get_api_settings
from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.enums import UserRole
from clipforge_core.models import User, UserSession
from clipforge_core.services.audit import record_audit
from clipforge_core.services.errors import ConflictError, InvalidInputError, NotFoundError

logger = structlog.get_logger(__name__)

MIN_PASSWORD_LENGTH = 12

_hasher = PasswordHasher()
# Quem erra o e-mail gasta o mesmo tempo de quem erra a senha, para não revelar quem existe.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def normalize_email(email: str) -> str:
    return email.strip().lower()


def validate_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise InvalidInputError(f"A senha precisa ter ao menos {MIN_PASSWORD_LENGTH} caracteres.")


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def authenticate(session: Session, email: str, password: str) -> User | None:
    user = session.scalar(select(User).where(User.email == normalize_email(email)))
    if not verify_password(user.password_hash if user else None, password):
        return None
    if user is None or not user.is_active:
        return None
    if _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = _hasher.hash(password)
    return user


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(session: Session, user: User) -> str:
    now = datetime.now(UTC)
    session.execute(
        delete(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at <= now)
    )
    token = secrets.token_urlsafe(32)
    ttl = timedelta(hours=get_api_settings().session_ttl_hours)
    session.add(UserSession(user_id=user.id, token_hash=_hash_token(token), expires_at=now + ttl))
    user.last_login_at = now
    return token


def resolve_session(session: Session, token: str) -> User | None:
    return session.scalar(
        select(User)
        .join(UserSession, UserSession.user_id == User.id)
        .where(
            UserSession.token_hash == _hash_token(token),
            UserSession.expires_at > datetime.now(UTC),
            User.is_active,
        )
    )


def delete_session(session: Session, token: str) -> None:
    session.execute(delete(UserSession).where(UserSession.token_hash == _hash_token(token)))


def csrf_token_for(session_token: str) -> str:
    """Derivado do token da sessão: quem não lê a sessão não consegue calcular."""
    return hmac.new(session_token.encode(), b"clipforge-csrf", hashlib.sha256).hexdigest()


def is_valid_csrf(session_token: str, candidate: str | None) -> bool:
    return candidate is not None and hmac.compare_digest(csrf_token_for(session_token), candidate)


def change_password(
    session: Session,
    user: User,
    *,
    current_password: str,
    new_password: str,
    keep_token: str,
    ip: str | None,
) -> None:
    if not verify_password(user.password_hash, current_password):
        raise InvalidInputError("A senha atual está incorreta.")
    validate_new_password(new_password)
    user.password_hash = _hasher.hash(new_password)
    session.execute(
        delete(UserSession).where(
            UserSession.user_id == user.id, UserSession.token_hash != _hash_token(keep_token)
        )
    )
    record_audit(
        session,
        action="user.password_changed",
        actor_id=user.id,
        entity_type="user",
        entity_id=user.id,
        ip=ip,
    )


def list_users(session: Session) -> list[User]:
    return list(session.scalars(select(User).order_by(User.email)))


def create_user(
    session: Session,
    *,
    email: str,
    password: str,
    role: UserRole,
    actor_id: uuid.UUID | None,
    ip: str | None,
) -> User:
    validate_new_password(password)
    user = User(
        id=uuid.uuid4(),
        email=normalize_email(email),
        password_hash=_hasher.hash(password),
        role=role.value,
    )
    session.add(user)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise ConflictError("Já existe um usuário com este e-mail.") from exc
    record_audit(
        session,
        action="user.created",
        actor_id=actor_id or user.id,
        entity_type="user",
        entity_id=user.id,
        after={"email": user.email, "role": user.role},
        ip=ip,
    )
    return user


def update_user(
    session: Session,
    user_id: uuid.UUID,
    *,
    role: UserRole | None,
    is_active: bool | None,
    password: str | None,
    actor_id: uuid.UUID,
    ip: str | None,
) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise NotFoundError("Usuário não encontrado.")
    # Impede o último administrador de se trancar para fora do sistema.
    if user.id == actor_id and (is_active is False or role not in (None, UserRole.ADMIN)):
        raise ConflictError("Você não pode remover o próprio acesso de administrador.")

    before = {"role": user.role, "is_active": user.is_active}
    if role is not None:
        user.role = role.value
    if is_active is not None:
        user.is_active = is_active
    if password is not None:
        validate_new_password(password)
        user.password_hash = _hasher.hash(password)
    if is_active is False or password is not None:
        session.execute(delete(UserSession).where(UserSession.user_id == user.id))
    record_audit(
        session,
        action="user.updated",
        actor_id=actor_id,
        entity_type="user",
        entity_id=user.id,
        before=before,
        after={
            "role": user.role,
            "is_active": user.is_active,
            "password_reset": password is not None,
        },
        ip=ip,
    )
    session.flush()
    return user


def ensure_initial_admin() -> None:
    """Cria o primeiro administrador a partir do ambiente, só se não houver nenhum usuário."""
    settings = get_api_settings()
    if not settings.admin_email or settings.admin_initial_password is None:
        return
    try:
        with get_session_factory()() as session:
            if session.scalar(select(func.count()).select_from(User)):
                return
            create_user(
                session,
                email=settings.admin_email,
                password=settings.admin_initial_password.get_secret_value(),
                role=UserRole.ADMIN,
                actor_id=None,
                ip=None,
            )
            session.commit()
            logger.info("initial_admin_created")
    except Exception as exc:
        logger.error("initial_admin_failed", error=repr(exc))
