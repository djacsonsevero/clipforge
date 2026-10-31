import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.enums import UserRole
from clipforge_core.models import AuditEvent, User, UserSession

from .conftest import PASSWORD

pytestmark = pytest.mark.integration

LOGIN = "/api/v1/auth/login"
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


def api_routes(app: FastAPI) -> list[tuple[str, str]]:
    """Todas as rotas protegidas: uma rota nova entra nestes testes automaticamente."""
    routes = []
    for path, operations in app.openapi()["paths"].items():
        if path.startswith("/api/v1/") and path != LOGIN:
            concrete = re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path)
            routes.extend((method.upper(), concrete) for method in operations)
    return routes


def test_every_route_requires_authentication(app: FastAPI) -> None:
    client = TestClient(app)
    routes = api_routes(app)
    assert len(routes) >= 15
    for method, path in routes:
        response = client.request(method, path, json={})
        assert response.status_code == 401, f"{method} {path} -> {response.status_code}"


def test_every_mutating_route_requires_csrf(app: FastAPI, login: Callable[..., TestClient]) -> None:
    client = login(UserRole.ADMIN)
    del client.headers["X-CSRF-Token"]
    mutating = [(m, p) for m, p in api_routes(app) if m in MUTATING]
    assert mutating
    for method, path in mutating:
        response = client.request(method, path, json={})
        # 422 significa que a validação do corpo veio antes da checagem de CSRF, o que também
        # bloqueia; o teste seguinte confirma a checagem com um corpo válido.
        assert response.status_code in (403, 422), f"{method} {path}"


def test_csrf_is_checked_on_valid_request(login: Callable[..., TestClient]) -> None:
    client = login(UserRole.ADMIN)
    token = client.headers.pop("X-CSRF-Token")
    body = {"name": "x", "url": "https://example.com/csrf", "category": "OTHER"}
    assert client.post("/api/v1/sources", json=body).status_code == 403
    wrong = client.post("/api/v1/sources", json=body, headers={"X-CSRF-Token": "a" * 64})
    assert wrong.status_code == 403
    right = client.post("/api/v1/sources", json=body, headers={"X-CSRF-Token": token})
    assert right.status_code == 201


def test_foreign_origin_is_rejected(login: Callable[..., TestClient]) -> None:
    client = login(UserRole.ADMIN)
    body = {"name": "x", "url": "https://example.com/origin", "category": "OTHER"}
    response = client.post("/api/v1/sources", json=body, headers={"Origin": "https://evil.example"})
    assert response.status_code == 403


def test_login_from_foreign_origin_is_rejected(app: FastAPI, make_user: Callable[..., str]) -> None:
    response = TestClient(app).post(
        LOGIN,
        json={"email": make_user(), "password": PASSWORD},
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403


def test_session_cookie_flags(app: FastAPI, make_user: Callable[..., str]) -> None:
    response = TestClient(app).post(LOGIN, json={"email": make_user(), "password": PASSWORD})
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert "path=/" in cookie


def test_only_the_token_hash_is_stored(app: FastAPI, make_user: Callable[..., str]) -> None:
    client = TestClient(app)
    client.post(LOGIN, json={"email": make_user(), "password": PASSWORD})
    token = client.cookies["clipforge_session"]
    with get_session_factory()() as session:
        hashes = session.scalars(select(UserSession.token_hash)).all()
    assert token not in hashes


def test_passwords_are_hashed_with_argon2(make_user: Callable[..., str]) -> None:
    email = make_user()
    with get_session_factory()() as session:
        stored = session.scalar(select(User.password_hash).where(User.email == email))
    assert stored is not None
    assert stored.startswith("$argon2id$")


def test_wrong_password_and_unknown_email_look_the_same(
    app: FastAPI, make_user: Callable[..., str]
) -> None:
    client = TestClient(app)
    wrong = client.post(LOGIN, json={"email": make_user(), "password": "incorreta-123456"})
    unknown = client.post(
        LOGIN, json={"email": f"{uuid.uuid4().hex}@example.com", "password": "incorreta-123456"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_email_is_case_insensitive(app: FastAPI, make_user: Callable[..., str]) -> None:
    email = make_user().upper()
    assert TestClient(app).post(LOGIN, json={"email": email, "password": PASSWORD}).is_success


def test_account_locks_after_repeated_failures(app: FastAPI, make_user: Callable[..., str]) -> None:
    client = TestClient(app)
    email = make_user()
    for _ in range(5):
        response = client.post(LOGIN, json={"email": email, "password": "incorreta-123456"})
        assert response.status_code == 401
    locked = client.post(LOGIN, json={"email": email, "password": PASSWORD})
    assert locked.status_code == 429


def test_success_resets_the_failure_count(app: FastAPI, make_user: Callable[..., str]) -> None:
    client = TestClient(app)
    email = make_user()
    for _ in range(4):
        client.post(LOGIN, json={"email": email, "password": "incorreta-123456"})
    assert client.post(LOGIN, json={"email": email, "password": PASSWORD}).status_code == 200
    for _ in range(4):
        client.post(LOGIN, json={"email": email, "password": "incorreta-123456"})
    assert client.post(LOGIN, json={"email": email, "password": PASSWORD}).status_code == 200


def test_logout_invalidates_the_session(login: Callable[..., TestClient]) -> None:
    client = login()
    token = client.cookies["clipforge_session"]
    assert client.post("/api/v1/auth/logout").status_code == 204
    client.cookies.set("clipforge_session", token)
    assert client.get("/api/v1/auth/me").status_code == 401


def test_expired_session_is_rejected(login: Callable[..., TestClient]) -> None:
    client = login()
    me = client.get("/api/v1/auth/me").json()["user"]
    with get_session_factory()() as session:
        session.execute(
            update(UserSession)
            .where(UserSession.user_id == uuid.UUID(me["id"]))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        session.commit()
    assert client.get("/api/v1/auth/me").status_code == 401


def test_change_password_revokes_other_sessions(
    app: FastAPI, make_user: Callable[..., str]
) -> None:
    email = make_user()
    first, second = TestClient(app), TestClient(app)
    token = first.post(LOGIN, json={"email": email, "password": PASSWORD}).json()["csrf_token"]
    second.post(LOGIN, json={"email": email, "password": PASSWORD})

    changed = first.post(
        "/api/v1/auth/change-password",
        json={"current_password": PASSWORD, "new_password": "outra-senha-segura-1"},
        headers={"X-CSRF-Token": token},
    )
    assert changed.status_code == 204
    assert first.get("/api/v1/auth/me").status_code == 200
    assert second.get("/api/v1/auth/me").status_code == 401
    old = TestClient(app).post(LOGIN, json={"email": email, "password": PASSWORD})
    assert old.status_code == 401
    new = TestClient(app).post(LOGIN, json={"email": email, "password": "outra-senha-segura-1"})
    assert new.status_code == 200


def test_change_password_requires_the_current_one(login: Callable[..., TestClient]) -> None:
    response = login().post(
        "/api/v1/auth/change-password",
        json={"current_password": "errada-1234567", "new_password": "outra-senha-segura-1"},
    )
    assert response.status_code == 422


def test_short_password_is_rejected(login: Callable[..., TestClient]) -> None:
    response = login().post(
        "/api/v1/users",
        json={"email": f"{uuid.uuid4().hex}@example.com", "password": "curta"},
    )
    assert response.status_code == 422


def test_duplicate_user_is_a_conflict(
    login: Callable[..., TestClient], make_user: Callable[..., str]
) -> None:
    response = login().post("/api/v1/users", json={"email": make_user(), "password": PASSWORD})
    assert response.status_code == 409


def test_deactivating_a_user_ends_their_sessions_and_blocks_login(
    login: Callable[..., TestClient], app: FastAPI
) -> None:
    admin = login(UserRole.ADMIN)
    reviewer = login(UserRole.REVIEWER)
    me = reviewer.get("/api/v1/auth/me").json()["user"]

    response = admin.patch(f"/api/v1/users/{me['id']}", json={"is_active": False})
    assert response.status_code == 200
    assert reviewer.get("/api/v1/auth/me").status_code == 401
    attempt = TestClient(app).post(LOGIN, json={"email": me["email"], "password": PASSWORD})
    assert attempt.status_code == 401


def test_admin_cannot_lock_themselves_out(login: Callable[..., TestClient]) -> None:
    admin = login(UserRole.ADMIN)
    me = admin.get("/api/v1/auth/me").json()["user"]
    assert admin.patch(f"/api/v1/users/{me['id']}", json={"is_active": False}).status_code == 409
    assert admin.patch(f"/api/v1/users/{me['id']}", json={"role": "reviewer"}).status_code == 409


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v1/users"),
        ("GET", "/api/v1/audit"),
        ("POST", "/api/v1/users"),
        ("POST", "/api/v1/sources"),
    ],
)
def test_reviewer_cannot_reach_admin_routes(
    login: Callable[..., TestClient], method: str, path: str
) -> None:
    assert login(UserRole.REVIEWER).request(method, path, json={}).status_code == 403


def test_audit_records_logins_without_secrets(login: Callable[..., TestClient]) -> None:
    client = login(UserRole.ADMIN)
    with get_session_factory()() as session:
        events = session.scalars(select(AuditEvent)).all()
    assert any(event.action == "auth.login" for event in events)
    for event in events:
        assert PASSWORD not in str(event.after)
    assert client.get("/api/v1/audit").json()["total"] > 0


def test_status_shows_components_to_logged_in_users(login: Callable[..., TestClient]) -> None:
    body = login(UserRole.REVIEWER).get("/api/v1/system/status").json()
    assert body["status"] == "ok", body
    assert body["worker"] == "up"
