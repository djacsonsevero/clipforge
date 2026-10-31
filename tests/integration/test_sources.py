import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.enums import UserRole
from clipforge_core.models import AuditEvent, SourcePermission, User
from clipforge_core.services.sources import check_source_usage

pytestmark = pytest.mark.integration

SOURCES = "/api/v1/sources"
REFERENCE = "https://example.com/licenca"


@pytest.fixture
def admin(login: Callable[..., TestClient]) -> TestClient:
    return login(UserRole.ADMIN)


def new_source(client: TestClient, **overrides: object) -> dict:
    body = {
        "name": "Canal de teste",
        "url": f"https://example.com/{uuid.uuid4().hex}",
        "category": "RELIGION",
        **overrides,
    }
    response = client.post(SOURCES, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def authorize(client: TestClient, source_id: str, **overrides: object) -> dict:
    body = {
        "status": "AUTHORIZED",
        "license_type": "CC_BY",
        "permission_reference": REFERENCE,
        **overrides,
    }
    response = client.post(f"{SOURCES}/{source_id}/permissions", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def gate(source_id: str):
    with get_session_factory()() as session:
        return check_source_usage(session, uuid.UUID(source_id))


def test_new_source_starts_pending_and_blocked(admin: TestClient) -> None:
    source = new_source(admin)
    assert source["decision"]["allowed"] is False
    assert source["decision"]["effective_status"] == "PENDING"
    assert gate(source["id"]).allowed is False


def test_create_cannot_authorize_through_extra_fields(admin: TestClient) -> None:
    source = new_source(admin, status="AUTHORIZED", permission_status="AUTHORIZED")
    assert source["decision"]["allowed"] is False


def test_authorizing_opens_the_gate(admin: TestClient) -> None:
    source = new_source(admin)
    updated = authorize(admin, source["id"])
    assert updated["decision"]["allowed"] is True
    assert updated["decision"]["requires_attribution"] is True
    assert gate(source["id"]).allowed is True


@pytest.mark.parametrize("reference", [None, "", "   "])
def test_authorizing_requires_a_reference(admin: TestClient, reference: str | None) -> None:
    source = new_source(admin)
    response = admin.post(
        f"{SOURCES}/{source['id']}/permissions",
        json={"status": "AUTHORIZED", "license_type": "CC_BY", "permission_reference": reference},
    )
    assert response.status_code == 422
    assert gate(source["id"]).allowed is False


@pytest.mark.parametrize("license_type", ["UNKNOWN", "STANDARD_COPYRIGHT"])
def test_cannot_authorize_a_license_that_grants_nothing(
    admin: TestClient, license_type: str
) -> None:
    source = new_source(admin)
    response = admin.post(
        f"{SOURCES}/{source['id']}/permissions",
        json={
            "status": "AUTHORIZED",
            "license_type": license_type,
            "permission_reference": REFERENCE,
        },
    )
    assert response.status_code == 422


def test_client_cannot_elevate_a_no_derivatives_license(admin: TestClient) -> None:
    source = new_source(admin)
    updated = authorize(
        admin,
        source["id"],
        license_type="CC_BY_ND",
        allows_derivatives=True,
        allows_commercial_use=True,
    )
    assert updated["permission"]["allows_derivatives"] is False
    assert updated["decision"]["reason"] == "DERIVATIVES_NOT_ALLOWED"


def test_non_commercial_is_blocked_while_channel_is_assumed_monetized(admin: TestClient) -> None:
    source = new_source(admin)
    updated = authorize(admin, source["id"], license_type="CC_BY_NC", allows_commercial_use=True)
    assert updated["decision"]["reason"] == "COMMERCIAL_USE_NOT_ALLOWED"


def test_share_alike_needs_acceptance(admin: TestClient) -> None:
    source = new_source(admin)
    refused = authorize(admin, source["id"], license_type="CC_BY_SA")
    assert refused["decision"]["reason"] == "SHARE_ALIKE_NOT_ACCEPTED"
    accepted = authorize(admin, source["id"], license_type="CC_BY_SA", share_alike_accepted=True)
    assert accepted["decision"]["allowed"] is True


def test_explicit_permission_defaults_to_denied(admin: TestClient) -> None:
    source = new_source(admin)
    updated = authorize(admin, source["id"], license_type="EXPLICIT_PERMISSION")
    assert updated["decision"]["allowed"] is False
    granted = authorize(
        admin,
        source["id"],
        license_type="EXPLICIT_PERMISSION",
        allows_derivatives=True,
        allows_commercial_use=True,
    )
    assert granted["decision"]["allowed"] is True


def test_expired_authorization_closes_the_gate_and_filters_as_expired(admin: TestClient) -> None:
    now = datetime.now(UTC)
    source = new_source(admin, name=f"expira-{uuid.uuid4().hex}")
    updated = authorize(
        admin,
        source["id"],
        valid_from=(now - timedelta(days=2)).isoformat(),
        valid_until=(now - timedelta(days=1)).isoformat(),
    )
    assert updated["decision"]["reason"] == "EXPIRED"
    assert gate(source["id"]).allowed is False

    listed = admin.get(SOURCES, params={"status": "EXPIRED", "q": source["name"]}).json()
    assert [item["id"] for item in listed["items"]] == [source["id"]]
    authorized = admin.get(SOURCES, params={"status": "AUTHORIZED", "q": source["name"]}).json()
    assert authorized["items"] == []


def test_timestamps_without_timezone_are_rejected(admin: TestClient) -> None:
    source = new_source(admin)
    response = admin.post(
        f"{SOURCES}/{source['id']}/permissions",
        json={
            "status": "AUTHORIZED",
            "license_type": "CC_BY",
            "permission_reference": REFERENCE,
            "valid_until": "2030-01-01T00:00:00",
        },
    )
    assert response.status_code == 422


def test_validity_end_must_follow_start(admin: TestClient) -> None:
    source = new_source(admin)
    now = datetime.now(UTC)
    response = admin.post(
        f"{SOURCES}/{source['id']}/permissions",
        json={
            "status": "AUTHORIZED",
            "license_type": "CC_BY",
            "permission_reference": REFERENCE,
            "valid_from": now.isoformat(),
            "valid_until": (now - timedelta(days=1)).isoformat(),
        },
    )
    assert response.status_code == 422


def test_revoking_closes_the_gate_and_preserves_history(admin: TestClient) -> None:
    source = new_source(admin)
    authorize(admin, source["id"])
    revoked = admin.post(
        f"{SOURCES}/{source['id']}/permissions",
        json={"status": "REJECTED", "license_type": "CC_BY", "notes": "titular revogou"},
    ).json()
    assert revoked["decision"]["allowed"] is False
    assert gate(source["id"]).allowed is False

    history = admin.get(f"{SOURCES}/{source['id']}/permissions").json()
    assert [item["status"] for item in history] == ["REJECTED", "AUTHORIZED", "PENDING"]


def test_latest_permission_wins_in_list_and_detail(admin: TestClient) -> None:
    name = f"ultima-{uuid.uuid4().hex}"
    source = new_source(admin, name=name)
    authorize(admin, source["id"])
    admin.post(
        f"{SOURCES}/{source['id']}/permissions",
        json={"status": "PENDING", "license_type": "UNKNOWN"},
    )
    listed = admin.get(SOURCES, params={"q": name}).json()
    assert listed["total"] == 1
    assert listed["items"][0]["decision"]["effective_status"] == "PENDING"


def test_archived_source_is_blocked_hidden_and_immutable(admin: TestClient) -> None:
    name = f"arquivo-{uuid.uuid4().hex}"
    source = new_source(admin, name=name)
    authorize(admin, source["id"])
    assert admin.delete(f"{SOURCES}/{source['id']}").status_code == 204

    assert gate(source["id"]).reason.value == "SOURCE_ARCHIVED"
    assert admin.get(SOURCES, params={"q": name}).json()["items"] == []
    response = admin.post(
        f"{SOURCES}/{source['id']}/permissions",
        json={"status": "AUTHORIZED", "license_type": "CC_BY", "permission_reference": REFERENCE},
    )
    assert response.status_code == 409


def test_duplicate_active_url_conflicts_but_archived_url_is_reusable(admin: TestClient) -> None:
    url = f"https://example.com/{uuid.uuid4().hex}"
    first = new_source(admin, url=url)
    duplicate = admin.post(SOURCES, json={"name": "b", "url": url, "category": "OTHER"})
    assert duplicate.status_code == 409
    admin.delete(f"{SOURCES}/{first['id']}")
    assert admin.post(SOURCES, json={"name": "b", "url": url, "category": "OTHER"}).is_success


def test_update_changes_fields_but_not_the_permission(admin: TestClient) -> None:
    source = new_source(admin)
    response = admin.put(
        f"{SOURCES}/{source['id']}",
        json={
            "name": "Novo nome",
            "url": "https://www.youtube.com/@canal",
            "category": "MYSTERIES",
            "permission_status": "AUTHORIZED",
        },
    )
    body = response.json()
    assert body["name"] == "Novo nome"
    assert body["platform"] == "YOUTUBE"
    assert body["decision"]["allowed"] is False


@pytest.mark.parametrize(
    ("url", "platform"),
    [
        ("https://www.youtube.com/@canal", "YOUTUBE"),
        ("https://youtu.be/abc", "YOUTUBE"),
        ("https://archive.org/details/x", "INTERNET_ARCHIVE"),
        ("https://commons.wikimedia.org/wiki/x", "WIKIMEDIA_COMMONS"),
        ("https://notyoutube.com/x", "OTHER"),
        ("https://youtube.com.evil.example/x", "OTHER"),
    ],
)
def test_platform_detection(admin: TestClient, url: str, platform: str) -> None:
    source = new_source(admin, url=f"{url}/{uuid.uuid4().hex}")
    assert source["platform"] == platform


@pytest.mark.parametrize(
    "overrides",
    [
        {"url": "javascript:alert(1)"},
        {"url": "ftp://example.com/x"},
        {"url": "nada"},
        {"category": "INVALIDA"},
        {"poll_interval_minutes": 1},
        {"poll_interval_minutes": 100000},
        {"language": "'; DROP TABLE sources; --"},
        {"name": ""},
    ],
)
def test_invalid_source_input_is_rejected(admin: TestClient, overrides: dict) -> None:
    body = {"name": "x", "url": f"https://example.com/{uuid.uuid4().hex}", "category": "OTHER"}
    assert admin.post(SOURCES, json={**body, **overrides}).status_code == 422


def test_search_treats_wildcards_literally(admin: TestClient) -> None:
    unique = uuid.uuid4().hex
    source = new_source(admin, name=f"{unique} 100% real")
    found = admin.get(SOURCES, params={"q": f"{unique} 100%"}).json()
    assert [item["id"] for item in found["items"]] == [source["id"]]
    assert admin.get(SOURCES, params={"q": f"{unique}%real"}).json()["items"] == []


def test_reviewer_reads_but_cannot_change(
    admin: TestClient, login: Callable[..., TestClient]
) -> None:
    source = new_source(admin)
    reviewer = login(UserRole.REVIEWER)
    assert reviewer.get(f"{SOURCES}/{source['id']}").status_code == 200
    assert reviewer.get(f"{SOURCES}/{source['id']}/permissions").status_code == 200
    assert reviewer.delete(f"{SOURCES}/{source['id']}").status_code == 403
    response = reviewer.post(
        f"{SOURCES}/{source['id']}/permissions",
        json={"status": "AUTHORIZED", "license_type": "CC_BY", "permission_reference": REFERENCE},
    )
    assert response.status_code == 403
    assert gate(source["id"]).allowed is False


def test_unknown_source_returns_404(admin: TestClient) -> None:
    assert admin.get(f"{SOURCES}/{uuid.uuid4()}").status_code == 404


def test_changes_are_audited(admin: TestClient) -> None:
    source = new_source(admin)
    authorize(admin, source["id"])
    admin.delete(f"{SOURCES}/{source['id']}")
    events = admin.get("/api/v1/audit", params={"entity_id": source["id"], "limit": 20}).json()
    actions = [item["action"] for item in events["items"]]
    assert actions.count("source.permission_recorded") == 2
    assert "source.created" in actions
    assert "source.archived" in actions
    assert all(item["actor_email"] for item in events["items"])


def _any_user_id() -> uuid.UUID:
    with get_session_factory()() as session:
        return session.scalars(select(User.id).limit(1)).one()


def test_database_refuses_changes_to_permission_history(admin: TestClient) -> None:
    source = new_source(admin)
    source_id = uuid.UUID(source["id"])
    with get_session_factory()() as session:
        with pytest.raises(DBAPIError, match="somente inserção"):
            session.execute(
                update(SourcePermission)
                .where(SourcePermission.source_id == source_id)
                .values(status="AUTHORIZED")
            )
        session.rollback()
        with pytest.raises(DBAPIError, match="somente inserção"):
            session.execute(delete(SourcePermission).where(SourcePermission.source_id == source_id))
        session.rollback()


def test_database_refuses_changes_to_audit_events(admin: TestClient) -> None:
    new_source(admin)
    with get_session_factory()() as session:
        with pytest.raises(DBAPIError, match="somente inserção"):
            session.execute(update(AuditEvent).values(action="adulterado"))
        session.rollback()
        with pytest.raises(DBAPIError, match="somente inserção"):
            session.execute(delete(AuditEvent))
        session.rollback()


def test_database_refuses_authorization_without_basis(admin: TestClient) -> None:
    """Última barreira, caso algum código novo contorne o serviço."""
    source = new_source(admin)
    with get_session_factory()() as session:
        session.add(
            SourcePermission(
                source_id=uuid.UUID(source["id"]),
                status="AUTHORIZED",
                license_type="CC_BY",
                recorded_by=_any_user_id(),
            )
        )
        with pytest.raises(IntegrityError, match="authorized_has_basis"):
            session.flush()
        session.rollback()


def test_database_refuses_invalid_status(admin: TestClient) -> None:
    source = new_source(admin)
    with get_session_factory()() as session:
        with pytest.raises(IntegrityError, match="status_valid"):
            session.execute(
                text(
                    "INSERT INTO source_permissions (source_id, status, license_type, recorded_by) "
                    "VALUES (:source, 'LIBERADO', 'CC_BY', :user)"
                ),
                {"source": source["id"], "user": _any_user_id()},
            )
        session.rollback()
