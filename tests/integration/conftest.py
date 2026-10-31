"""Banco temporário com as migrações reais, para testar a API sem tocar nos dados da pilha."""

import os
import uuid
from collections.abc import Callable, Iterator

import pytest
from alembic import command
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url, text

from clipforge_api.auth import service as auth_service
from clipforge_api.config import get_api_settings
from clipforge_api.main import create_app
from clipforge_core.config import get_settings
from clipforge_core.db.migration_state import alembic_config
from clipforge_core.db.session import get_engine, get_session_factory
from clipforge_core.domain.enums import UserRole

PASSWORD = "senha-de-teste-123"


def _clear_caches() -> None:
    get_settings.cache_clear()
    get_api_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()


@pytest.fixture(scope="module")
def temp_database() -> Iterator[str]:
    original = os.environ["DATABASE_URL"]
    url = make_url(original)
    name = f"test_{uuid.uuid4().hex}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))

    temp_url = url.set(database=name).render_as_string(hide_password=False)
    os.environ["DATABASE_URL"] = temp_url
    _clear_caches()
    try:
        config = alembic_config()
        config.set_main_option("sqlalchemy.url", temp_url.replace("%", "%%"))
        command.upgrade(config, "head")
        yield temp_url
    finally:
        get_engine().dispose()
        os.environ["DATABASE_URL"] = original
        _clear_caches()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="module")
def app(temp_database: str) -> FastAPI:
    return create_app()


@pytest.fixture(scope="module")
def make_user(app: FastAPI) -> Callable[..., str]:
    def _make(role: UserRole = UserRole.ADMIN, password: str = PASSWORD) -> str:
        email = f"{uuid.uuid4().hex}@example.com"
        with get_session_factory()() as session:
            auth_service.create_user(
                session, email=email, password=password, role=role, actor_id=None, ip=None
            )
            session.commit()
        return email

    return _make


@pytest.fixture(scope="module")
def login(app: FastAPI, make_user: Callable[..., str]) -> Callable[..., TestClient]:
    """Devolve um cliente autenticado, com o cabeçalho CSRF já configurado."""

    def _login(role: UserRole = UserRole.ADMIN) -> TestClient:
        client = TestClient(app)
        response = client.post(
            "/api/v1/auth/login", json={"email": make_user(role), "password": PASSWORD}
        )
        assert response.status_code == 200, response.text
        client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
        return client

    return _login
