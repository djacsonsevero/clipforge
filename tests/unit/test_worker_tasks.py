from pathlib import Path

import pytest

from clipforge_core import config
from clipforge_worker.tasks import system


@pytest.fixture
def healthy_dependencies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "check_database", lambda: None)
    monkeypatch.setattr(system, "check_media_storage", lambda: None)
    monkeypatch.setattr(system, "ffmpeg_version", lambda: "ffmpeg version 7.1")


@pytest.mark.usefixtures("healthy_dependencies")
def test_ping_reports_ffmpeg_version() -> None:
    assert system.ping()["ffmpeg"] == "ffmpeg version 7.1"


@pytest.mark.usefixtures("healthy_dependencies")
def test_ping_fails_when_database_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail() -> None:
        raise ConnectionError

    monkeypatch.setattr(system, "check_database", fail)
    with pytest.raises(ConnectionError):
        system.ping()


def test_media_storage_check_leaves_no_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path))
    config.get_settings.cache_clear()
    try:
        system.check_media_storage()
    finally:
        config.get_settings.cache_clear()
    assert list(tmp_path.iterdir()) == []


def test_media_storage_check_fails_when_directory_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path / "missing"))
    config.get_settings.cache_clear()
    try:
        with pytest.raises(FileNotFoundError):
            system.check_media_storage()
    finally:
        config.get_settings.cache_clear()
