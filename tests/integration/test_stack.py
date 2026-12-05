"""Testes contra a pilha real. Rodam dentro do contêiner `tests`, ver docs/07-instalacao.md."""

import os
import uuid
from collections.abc import Iterator

import httpx2
import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, make_url, select, text
from sqlalchemy.orm import Session

from clipforge_core.config import get_settings
from clipforge_core.db.migration_state import alembic_config
from clipforge_core.models import Setting
from clipforge_core.queue import celery_app
from clipforge_core.services.scheduler_state import read_tick

pytestmark = pytest.mark.integration

BASE_URL = os.environ.get("STACK_BASE_URL", "http://nginx:8080")
TEST_LOGIN_DOMAIN = "teste-de-limite.invalid"


@pytest.fixture
def http() -> Iterator[httpx2.Client]:
    with httpx2.Client(base_url=BASE_URL, timeout=15) as client:
        yield client


def test_api_is_ready_through_nginx(http: httpx2.Client) -> None:
    response = http.get("/api/health/ready")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "ready": True,
        "database": "up",
        "migrations": "up",
        "redis": "up",
    }


def test_system_status_requires_login_through_nginx(http: httpx2.Client) -> None:
    assert http.get("/api/v1/system/status").status_code == 401


def test_content_security_policy_on_panel(http: httpx2.Client) -> None:
    policy = http.get("/login").headers["content-security-policy"]
    assert "frame-ancestors 'none'" in policy
    assert "connect-src 'self'" in policy


def test_web_panel_is_served_through_nginx(http: httpx2.Client) -> None:
    response = http.get("/login")
    assert response.status_code == 200
    assert "ClipForge" in response.text


def test_security_headers_are_applied(http: httpx2.Client) -> None:
    for path in ("/login", "/api/health/live"):
        headers = http.get(path).headers
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"
        assert "nginx/" not in headers.get("server", "")


def test_task_round_trip_through_worker() -> None:
    """Valida Redis, worker, banco a partir do worker, volume de mídia e FFmpeg de uma vez."""
    result = celery_app.send_task("system.ping").get(timeout=30)
    assert result["ffmpeg"].startswith("ffmpeg version")


def test_scheduler_cycle_runs_through_the_worker_and_reports_life() -> None:
    assert "created" in celery_app.send_task("discovery.dispatch").get(timeout=30)
    assert read_tick() is not None


def test_media_queue_has_a_worker() -> None:
    result = celery_app.send_task("system.ping", queue="media").get(timeout=30)
    assert result["hostname"]


def test_upload_route_accepts_bodies_over_the_general_limit(http: httpx2.Client) -> None:
    """A API recusa sem ler o corpo, e por isso o Nginx às vezes responde 502 em vez de 401.
    O que importa aqui: nunca 413, que indicaria o limite geral aplicado a esta rota.
    """
    body = b"x" * (11 * 1024 * 1024)
    path = f"/api/v1/discovery/videos/{uuid.uuid4()}/asset"
    assert http.put(path, params={"filename": "a.mp4"}, content=body).status_code in {401, 502}
    assert http.put("/api/v1/sources/x", content=body).status_code == 413


def test_settings_table_accepts_json() -> None:
    engine = create_engine(get_settings().database_url.get_secret_value())
    key = f"test.{uuid.uuid4().hex}"
    with Session(engine) as session, session.begin():
        session.add(Setting(key=key, value={"enabled": True}))
    with Session(engine) as session, session.begin():
        stored = session.scalars(select(Setting).where(Setting.key == key)).one()
        assert stored.value == {"enabled": True}
        assert stored.created_at is not None
        session.delete(stored)
    engine.dispose()


def test_migrations_upgrade_and_downgrade_on_a_clean_database() -> None:
    """Roda em um banco temporário, para não tocar nos dados da pilha."""
    url = make_url(get_settings().database_url.get_secret_value())
    name = f"migrations_{uuid.uuid4().hex}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    temp_url = url.set(database=name)
    temp_engine = create_engine(temp_url)
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        config = alembic_config()
        config.set_main_option(
            "sqlalchemy.url", temp_url.render_as_string(hide_password=False).replace("%", "%%")
        )

        command.upgrade(config, "head")
        assert "settings" in inspect(temp_engine).get_table_names()
        # Falha se um modelo mudou sem a migração correspondente.
        command.check(config)

        command.downgrade(config, "base")
        assert "settings" not in inspect(temp_engine).get_table_names()

        command.upgrade(config, "head")
        assert "settings" in inspect(temp_engine).get_table_names()
    finally:
        temp_engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


def test_login_rate_limit_returns_429(http: httpx2.Client) -> None:
    """Um e-mail por tentativa: assim o 429 só pode vir do limite por IP, não do por conta.

    Este teste roda contra a pilha real e deixa tentativas falhas na auditoria. O domínio
    reservado .invalid (RFC 2606) deixa claro, no painel, que elas vieram dos testes.
    """
    statuses = {
        http.post(
            "/api/v1/auth/login",
            json={
                "email": f"{uuid.uuid4().hex}@{TEST_LOGIN_DOMAIN}",
                "password": "incorreta-123456",
            },
        ).status_code
        for _ in range(15)
    }
    assert statuses == {401, 429}


def test_rate_limit_returns_429(http: httpx2.Client) -> None:
    """Fica por último: esgota o limite do endereço do contêiner de testes."""
    statuses = {http.get("/api/health/live").status_code for _ in range(200)}
    assert 429 in statuses
