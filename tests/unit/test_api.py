from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from clipforge_api import checks
from clipforge_api.checks import ComponentStatus
from clipforge_api.dependencies import authenticated
from clipforge_api.main import create_app

UP = ComponentStatus.UP
DOWN = ComponentStatus.DOWN


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app()
    # A autenticação tem testes próprios, contra o banco, em tests/integration/test_auth.py.
    app.dependency_overrides[authenticated] = lambda: None
    with TestClient(app) as test_client:
        yield test_client


def set_components(
    monkeypatch: pytest.MonkeyPatch,
    database: ComponentStatus = UP,
    migrations: ComponentStatus = UP,
    redis: ComponentStatus = UP,
    worker: ComponentStatus = UP,
) -> None:
    monkeypatch.setattr(checks, "check_database", lambda: database)
    monkeypatch.setattr(checks, "check_migrations", lambda: migrations)
    monkeypatch.setattr(checks, "check_redis", lambda: redis)
    monkeypatch.setattr(checks, "check_worker", lambda: worker)


def test_live_does_not_touch_dependencies(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_components(monkeypatch, database=DOWN, redis=DOWN)
    assert client.get("/api/health/live").status_code == 200


def test_ready_when_all_dependencies_are_up(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_components(monkeypatch)
    response = client.get("/api/health/ready")
    assert response.status_code == 200
    assert response.json()["ready"] is True


@pytest.mark.parametrize("component", ["database", "migrations", "redis"])
def test_not_ready_when_a_dependency_is_down(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, component: str
) -> None:
    set_components(monkeypatch, **{component: DOWN})
    response = client.get("/api/health/ready")
    assert response.status_code == 503
    assert response.json()["ready"] is False
    assert response.json()[component] == "down"


def test_worker_down_degrades_status_but_not_readiness(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_components(monkeypatch, worker=DOWN)
    assert client.get("/api/health/ready").status_code == 200

    body = client.get("/api/v1/system/status").json()
    assert body["status"] == "degraded"
    assert body["worker"] == "down"


def test_status_skips_worker_ping_when_redis_is_down(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def must_not_run() -> ComponentStatus:
        raise AssertionError("não deve consultar o worker sem broker")

    set_components(monkeypatch, redis=DOWN)
    monkeypatch.setattr(checks, "check_worker", must_not_run)
    assert client.get("/api/v1/system/status").json()["worker"] == "down"


def test_failed_check_is_reported_without_leaking_details(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode() -> bool:
        raise RuntimeError("postgresql://user:hunter2@db/app connection refused")

    monkeypatch.setattr(checks, "_ping_database", explode)
    monkeypatch.setattr(checks, "check_redis", lambda: UP)
    response = client.get("/api/health/ready")
    assert response.status_code == 503
    assert "hunter2" not in response.text


def test_request_id_is_generated_when_absent(client: TestClient) -> None:
    assert len(client.get("/api/health/live").headers["x-request-id"]) == 32


def test_valid_request_id_is_preserved(client: TestClient) -> None:
    response = client.get("/api/health/live", headers={"x-request-id": "abc-12345"})
    assert response.headers["x-request-id"] == "abc-12345"


def test_unsafe_request_id_is_replaced(client: TestClient) -> None:
    response = client.get("/api/health/live", headers={"x-request-id": "bad id {injected}"})
    assert "injected" not in response.headers["x-request-id"]


def test_docs_are_disabled_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    from clipforge_core.config import get_settings

    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as production_client:
            assert production_client.get("/api/docs").status_code == 404
            assert production_client.get("/api/openapi.json").status_code == 404
    finally:
        get_settings.cache_clear()
