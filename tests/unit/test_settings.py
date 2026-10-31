import pytest
from pydantic import ValidationError

from clipforge_core.config import Settings


def test_secrets_do_not_appear_in_repr() -> None:
    settings = Settings(
        database_url="postgresql+psycopg://user:db-secret@db/app",
        redis_url="redis://:redis-secret@redis:6379/0",
    )
    assert "db-secret" not in repr(settings)
    assert "redis-secret" not in repr(settings)


def test_missing_required_settings_fail_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL")
    with pytest.raises(ValidationError):
        Settings()


def test_invalid_app_env_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "staging")
    with pytest.raises(ValidationError):
        Settings()
