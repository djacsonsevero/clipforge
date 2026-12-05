"""Recebimento e transcrição contra banco e FFmpeg reais, com um motor de transcrição falso."""

import itertools
import subprocess
import uuid
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from clipforge_core.config import get_settings
from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.catalog import CatalogTransientError
from clipforge_core.domain.enums import AssetKind, UserRole
from clipforge_core.domain.transcript import (
    TranscriptResult,
    TranscriptSegmentData,
    TranscriptWord,
)
from clipforge_core.models import (
    ProcessingJob,
    SourceVideo,
    Transcript,
    TranscriptSegment,
    VideoAsset,
)
from clipforge_core.services import clip_selection, discovery, jobs, media
from clipforge_worker import fetching
from clipforge_worker.runner import run_job
from clipforge_worker.tasks import ai as ai_tasks
from clipforge_worker.tasks import media as media_tasks

pytestmark = pytest.mark.integration

SOURCES = "/api/v1/sources"
VIDEOS = "/api/v1/discovery/videos"
REFERENCE = "https://example.com/licenca"
FREQUENCIES = itertools.count(300, 7)
SEGMENT = TranscriptSegmentData(
    start_ms=12400,
    end_ms=15900,
    text="Existe uma coisa",
    confidence=0.9,
    words=(TranscriptWord(12400, 12900, "Existe", 0.95), TranscriptWord(13000, 13200, "uma", 0.9)),
)


class FakeEngine:
    name = "falso"
    model = "teste"

    def __init__(self, segments: tuple[TranscriptSegmentData, ...] = (SEGMENT,)) -> None:
        self.segments = segments
        self.calls: list[tuple[Path, str | None]] = []
        self.glossaries: list[list[str]] = []

    def transcribe(
        self,
        audio: Path,
        *,
        language: str | None,
        on_progress: Callable[[float], None] | None = None,
        glossary: Sequence[str] = (),
    ) -> TranscriptResult:
        self.calls.append((audio, language))
        self.glossaries.append(list(glossary))
        if on_progress is not None:
            on_progress(0.5)
        assert audio.stat().st_size > 0
        return TranscriptResult(language="pt", segments=self.segments)


class FakeTask:
    def __init__(self) -> None:
        self.request = SimpleNamespace(id=str(uuid.uuid4()))

    def retry(self, *, countdown: float, max_retries: int | None) -> Exception:
        return RuntimeError(f"retry em {countdown}")


@pytest.fixture
def admin(login: Callable[..., TestClient]) -> TestClient:
    return login(UserRole.ADMIN)


@pytest.fixture(autouse=True)
def media_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("MEDIA_ROOT", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    monkeypatch.undo()
    get_settings.cache_clear()


@pytest.fixture
def enqueued(monkeypatch: pytest.MonkeyPatch) -> list[ProcessingJob]:
    sent: list[ProcessingJob] = []
    monkeypatch.setattr(jobs, "enqueue", sent.append)
    return sent


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> FakeEngine:
    fake = FakeEngine()
    monkeypatch.setattr(media_tasks, "build_engine", lambda: fake)
    return fake


def new_source(client: TestClient, *, authorize: bool = True) -> str:
    response = client.post(
        SOURCES,
        json={
            "name": "Acervo",
            "url": f"https://acervo.example/{uuid.uuid4().hex}",
            "category": "RELIGION",
        },
    )
    assert response.status_code == 201, response.text
    source_id = response.json()["id"]
    if authorize:
        saved = client.post(
            f"{SOURCES}/{source_id}/permissions",
            json={
                "status": "AUTHORIZED",
                "license_type": "OWN_CONTENT",
                "permission_reference": REFERENCE,
            },
        )
        assert saved.status_code == 201, saved.text
    return source_id


def new_video(client: TestClient, source_id: str | None = None) -> tuple[str, str]:
    source = source_id or new_source(client)
    response = client.post(f"{SOURCES}/{source}/videos", json={"title": "Entrevista"})
    assert response.status_code == 201, response.text
    return source, response.json()["id"]


def audio_bytes(tmp_path: Path) -> bytes:
    """Um tom diferente a cada chamada: arquivos iguais são recusados como duplicados."""
    frequency = next(FREQUENCIES)
    path = tmp_path / f"gerado-{uuid.uuid4().hex}.mp3"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={frequency}:duration=2",
            "-y",
            str(path),
        ],
        check=True,
        timeout=60,
    )
    content = path.read_bytes()
    path.unlink()
    return content


def upload(client: TestClient, video_id: str, content: bytes, filename: str = "video.mp3") -> Any:
    return client.put(f"{VIDEOS}/{video_id}/asset", params={"filename": filename}, content=content)


def video_status(video_id: str) -> str:
    return get_row(video_id).processing_status


def get_row(video_id: str) -> SourceVideo:
    with get_session_factory()() as session:
        video = session.get(SourceVideo, uuid.UUID(video_id))
        assert video is not None
        return video


def assets_of(video_id: str) -> list[VideoAsset]:
    with get_session_factory()() as session:
        return list(
            session.scalars(
                select(VideoAsset).where(VideoAsset.source_video_id == uuid.UUID(video_id))
            )
        )


def files_under(root: Path) -> list[Path]:
    return [item for item in root.rglob("*") if item.is_file()]


def run_sent(sent: list[ProcessingJob]) -> None:
    """Executa os jobs enfileirados, na ordem, como o worker de mídia faria."""
    works = {
        media.DOWNLOAD_ASSET_JOB: media_tasks.download_work,
        media.EXTRACT_AUDIO_JOB: media_tasks.extract_audio_work,
        media.TRANSCRIBE_JOB: media_tasks.transcribe_work,
        # Sem chave de IA nos testes: a seleção é pulada e o vídeo fica transcrito.
        clip_selection.SELECT_CLIPS_JOB: ai_tasks.select_clips_work,
    }
    while sent:
        job = sent.pop(0)
        run_job(FakeTask(), str(job.id), works[job.job_type])


def latest_job(video_id: str) -> ProcessingJob:
    with get_session_factory()() as session:
        job = session.scalar(
            select(ProcessingJob)
            .where(ProcessingJob.entity_id == video_id)
            .order_by(ProcessingJob.created_at.desc())
            .limit(1)
        )
        assert job is not None
        return job


# Caminho completo


def test_uploaded_file_becomes_a_transcript_with_word_timestamps(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    engine: FakeEngine,
    tmp_path: Path,
    media_root: Path,
) -> None:
    _, video_id = new_video(admin)
    assert video_status(video_id) == "AWAITING_ASSET"
    content = audio_bytes(tmp_path)

    response = upload(admin, video_id, content, "Minha Entrevista.mp3")
    assert response.status_code == 202, response.text
    assert video_status(video_id) == "DOWNLOADED"
    run_sent(enqueued)
    assert video_status(video_id) == "TRANSCRIBED"
    # A transcrição encadeia a seleção de cortes; sem chave de IA, ela espera.
    selection = latest_job(video_id)
    assert selection.job_type == clip_selection.SELECT_CLIPS_JOB
    assert selection.status == "SKIPPED"
    assert selection.error_type == clip_selection.NOT_CONFIGURED_REASON
    listed_jobs = admin.get("/api/v1/jobs", params={"entity_id": video_id}).json()["items"]
    assert {job["entity_label"] for job in listed_jobs} == {"Entrevista"}
    transcribe_job = next(job for job in listed_jobs if job["job_type"] == media.TRANSCRIBE_JOB)
    assert transcribe_job["progress"] == 1.0

    assert engine.calls[0][1] == "pt"
    assert engine.glossaries == [[]]  # sem perfil cadastrado neste banco de teste
    kinds = {asset.kind: asset for asset in assets_of(video_id)}
    original = kinds["original"]
    assert original.acquisition_method == "manual_upload"
    assert original.acquired_from == "Minha Entrevista.mp3"
    assert original.size_bytes == len(content)
    assert original.codec == "mp3"
    assert original.duration_seconds == 2
    assert get_row(video_id).duration_seconds == 2
    assert kinds["audio"].codec == "pcm_s16le"
    assert kinds["audio"].acquisition_method == "derived"

    transcript = admin.get(f"{VIDEOS}/{video_id}/transcript").json()
    assert transcript["total_segments"] == 1
    assert transcript["language"] == "pt"
    segment = transcript["segments"][0]
    assert (segment["start_ms"], segment["end_ms"]) == (12400, 15900)
    assert segment["text"] == "Existe uma coisa"
    assert segment["words"][0] == {
        "start_ms": 12400,
        "end_ms": 12900,
        "text": "Existe",
        "confidence": 0.95,
    }

    listed = admin.get(f"{VIDEOS}/{video_id}/assets").json()
    assert {item["kind"] for item in listed} == {"original", "audio"}
    assert all(not item.get("storage_key") for item in listed)
    storage = admin.get("/api/v1/discovery/storage").json()
    assert storage["original_count"] >= 1
    assert storage["free_bytes"] > 0
    assert len(files_under(media_root)) == 2


def test_upload_is_audited(
    admin: TestClient, enqueued: list[ProcessingJob], tmp_path: Path
) -> None:
    _, video_id = new_video(admin)
    upload(admin, video_id, audio_bytes(tmp_path))
    events = admin.get("/api/v1/audit", params={"entity_id": video_id, "limit": 20}).json()
    actions = [item["action"] for item in events["items"]]
    assert {"video.created", "video.asset_uploaded"} <= set(actions)


# Portão


def test_manual_video_needs_an_authorized_source(admin: TestClient) -> None:
    source = new_source(admin, authorize=False)
    response = admin.post(f"{SOURCES}/{source}/videos", json={"title": "x"})
    assert response.status_code == 409


def test_youtube_source_refuses_manual_videos(admin: TestClient) -> None:
    response = admin.post(
        SOURCES,
        json={
            "name": "Canal",
            "url": f"https://www.youtube.com/@c{uuid.uuid4().hex[:10]}",
            "category": "RELIGION",
        },
    )
    source = response.json()["id"]
    assert admin.post(f"{SOURCES}/{source}/videos", json={"title": "x"}).status_code == 409


def revoke(client: TestClient, source_id: str) -> None:
    response = client.post(
        f"{SOURCES}/{source_id}/permissions",
        json={"status": "REJECTED", "license_type": "OWN_CONTENT"},
    )
    assert response.status_code == 201


def test_revoked_source_refuses_upload_and_keeps_no_file(
    admin: TestClient, enqueued: list[ProcessingJob], tmp_path: Path, media_root: Path
) -> None:
    source, video_id = new_video(admin)
    revoke(admin, source)
    assert upload(admin, video_id, audio_bytes(tmp_path)).status_code == 409
    assert enqueued == []
    assert files_under(media_root) == []
    assert assets_of(video_id) == []


def test_revocation_during_the_upload_discards_the_file(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    tmp_path: Path,
    media_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, video_id = new_video(admin)
    content = audio_bytes(tmp_path)
    original = media.register_upload

    def revoke_first(*args: Any, **kwargs: Any) -> Any:
        revoke(admin, source)
        return original(*args, **kwargs)

    monkeypatch.setattr(media, "register_upload", revoke_first)
    assert upload(admin, video_id, content).status_code == 409
    assert files_under(media_root) == []
    assert assets_of(video_id) == []
    assert video_status(video_id) == "AWAITING_ASSET"


@pytest.mark.parametrize("stage", ["extract", "transcribe"])
def test_revoked_permission_stops_each_processing_step(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    engine: FakeEngine,
    tmp_path: Path,
    stage: str,
) -> None:
    source, video_id = new_video(admin)
    upload(admin, video_id, audio_bytes(tmp_path))
    if stage == "transcribe":
        job = enqueued.pop(0)
        run_job(FakeTask(), str(job.id), media_tasks.extract_audio_work)
    revoke(admin, source)
    run_sent(enqueued)

    assert engine.calls == []
    assert latest_job(video_id).status == "SKIPPED"
    row = get_row(video_id)
    assert row.processing_status == "FAILED"
    assert row.rejection_reason == "STATUS_NOT_AUTHORIZED"
    assert admin.post(f"{VIDEOS}/{video_id}/retry").status_code == 409


def test_revocation_during_transcription_discards_the_result(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, video_id = new_video(admin)
    upload(admin, video_id, audio_bytes(tmp_path))

    class RevokingEngine(FakeEngine):
        def transcribe(
            self, audio: Path, *, language: str | None, on_progress: Any = None, glossary: Any = ()
        ) -> TranscriptResult:
            revoke(admin, source)
            return super().transcribe(audio, language=language)

    monkeypatch.setattr(media_tasks, "build_engine", RevokingEngine)
    run_sent(enqueued)
    assert video_status(video_id) == "FAILED"
    assert admin.get(f"{VIDEOS}/{video_id}/transcript").status_code == 404


def test_rejected_youtube_video_refuses_file(admin: TestClient, tmp_path: Path) -> None:
    """Vídeo sem selo CC em fonte CC: o portão por vídeo barra o envio, mesmo pela API."""
    source = admin.post(
        SOURCES,
        json={
            "name": "Canal",
            "url": f"https://www.youtube.com/@c{uuid.uuid4().hex[:10]}",
            "category": "RELIGION",
        },
    ).json()["id"]
    admin.post(
        f"{SOURCES}/{source}/permissions",
        json={"status": "AUTHORIZED", "license_type": "CC_BY", "permission_reference": REFERENCE},
    )
    with get_session_factory()() as session:
        video = SourceVideo(
            source_id=uuid.UUID(source),
            source_video_id="abcdefghijk",
            source_url="https://www.youtube.com/watch?v=abcdefghijk",
            permission_status="REJECTED",
            license_type="STANDARD_COPYRIGHT",
            platform_license="STANDARD",
            processing_status="REJECTED",
            metadata_refreshed_at=datetime.now(UTC),
        )
        session.add(video)
        session.commit()
        video_id = str(video.id)
    assert upload(admin, video_id, audio_bytes(tmp_path)).status_code == 409


# Validação do envio


@pytest.mark.parametrize("filename", ["script.sh", "playlist.m3u8", "sem_extensao"])
def test_unsupported_extensions_are_refused(admin: TestClient, filename: str) -> None:
    _, video_id = new_video(admin)
    assert upload(admin, video_id, b"x", filename).status_code == 422


def test_empty_upload_is_refused_and_removed(admin: TestClient, media_root: Path) -> None:
    _, video_id = new_video(admin)
    assert upload(admin, video_id, b"").status_code == 422
    assert files_under(media_root) == []
    assert video_status(video_id) == "AWAITING_ASSET"


def test_upload_over_the_limit_is_refused(
    admin: TestClient, media_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, video_id = new_video(admin)
    monkeypatch.setattr(media, "BYTES_PER_GB", 1)
    from clipforge_api.routers import media as media_router

    monkeypatch.setattr(media_router, "BYTES_PER_GB", 10)
    response = upload(admin, video_id, b"x" * 1000)
    assert response.status_code == 413
    assert files_under(media_root) == []


def test_upload_without_free_space_is_refused(
    admin: TestClient, media_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, video_id = new_video(admin)
    monkeypatch.setattr(media, "has_enough_space", lambda *_: False)
    assert upload(admin, video_id, b"x").status_code == 507
    assert files_under(media_root) == []


def test_duplicate_file_is_refused_and_second_copy_removed(
    admin: TestClient, enqueued: list[ProcessingJob], tmp_path: Path, media_root: Path
) -> None:
    content = audio_bytes(tmp_path)
    _, first = new_video(admin)
    _, second = new_video(admin)
    assert upload(admin, first, content).status_code == 202
    response = upload(admin, second, content)
    assert response.status_code == 409
    assert "já foi recebido" in response.json()["detail"]
    assert video_status(second) == "AWAITING_ASSET"
    assert len(files_under(media_root)) == 1


def test_second_upload_to_the_same_video_is_refused(
    admin: TestClient, enqueued: list[ProcessingJob], tmp_path: Path
) -> None:
    _, video_id = new_video(admin)
    assert upload(admin, video_id, audio_bytes(tmp_path)).status_code == 202
    assert upload(admin, video_id, audio_bytes(tmp_path)).status_code == 409


def test_broker_failure_after_upload_marks_failure_and_allows_retry(
    admin: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_: ProcessingJob) -> None:
        raise ConnectionError

    monkeypatch.setattr(jobs, "enqueue", fail)
    _, video_id = new_video(admin)
    assert upload(admin, video_id, audio_bytes(tmp_path)).status_code == 503
    assert video_status(video_id) == "FAILED"
    assert len(assets_of(video_id)) == 1


# Falhas e repetição


def test_corrupt_file_fails_clearly_and_retry_reaches_the_same_error(
    admin: TestClient, enqueued: list[ProcessingJob], engine: FakeEngine
) -> None:
    _, video_id = new_video(admin)
    assert upload(admin, video_id, b"nao e um video" * 100).status_code == 202
    run_sent(enqueued)
    assert video_status(video_id) == "FAILED"
    job = latest_job(video_id)
    assert job.status == "FAILED"
    assert "corrompido" in (job.error_message or "")
    assert engine.calls == []

    assert admin.post(f"{VIDEOS}/{video_id}/retry").status_code == 202
    assert video_status(video_id) == "DOWNLOADED"
    run_sent(enqueued)
    assert video_status(video_id) == "FAILED"


def test_no_speech_fails_with_a_clear_message(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(media_tasks, "build_engine", lambda: FakeEngine(()))
    _, video_id = new_video(admin)
    upload(admin, video_id, audio_bytes(tmp_path))
    run_sent(enqueued)
    assert video_status(video_id) == "FAILED"
    assert "Nenhuma fala" in (latest_job(video_id).error_message or "")


def test_retry_reuses_extracted_audio_and_replaces_nothing_twice(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, video_id = new_video(admin)
    upload(admin, video_id, audio_bytes(tmp_path))
    monkeypatch.setattr(media_tasks, "build_engine", lambda: FakeEngine(()))
    run_sent(enqueued)
    assert video_status(video_id) == "FAILED"

    monkeypatch.setattr(media_tasks, "build_engine", FakeEngine)
    assert admin.post(f"{VIDEOS}/{video_id}/retry").status_code == 202
    run_sent(enqueued)
    assert video_status(video_id) == "TRANSCRIBED"
    assert sum(item.kind == AssetKind.AUDIO.value for item in assets_of(video_id)) == 1
    with get_session_factory()() as session:
        active = session.scalars(
            select(Transcript).where(
                Transcript.source_video_id == uuid.UUID(video_id), Transcript.is_active
            )
        ).all()
    assert len(active) == 1


def test_retry_only_applies_to_failed_videos(admin: TestClient) -> None:
    _, video_id = new_video(admin)
    assert admin.post(f"{VIDEOS}/{video_id}/retry").status_code == 409


def test_stale_job_releases_the_video(
    admin: TestClient, enqueued: list[ProcessingJob], tmp_path: Path
) -> None:
    """Worker morto no meio: o vídeo não pode ficar para sempre em "transcrevendo"."""
    _, video_id = new_video(admin)
    upload(admin, video_id, audio_bytes(tmp_path))
    job = enqueued.pop(0)
    with get_session_factory()() as session:
        jobs.claim_job(session, job.id, "tarefa")
        session.execute(
            update(SourceVideo)
            .where(SourceVideo.id == uuid.UUID(video_id))
            .values(processing_status="TRANSCRIBING")
        )
        session.commit()
    with get_session_factory()() as session:
        jobs.reap_stale_jobs(session, now=datetime.now(UTC) + timedelta(hours=1))
        session.commit()
    assert video_status(video_id) == "FAILED"
    assert latest_job(video_id).error_type == "STALE"


def test_media_queue_waits_longer_before_being_called_stale(
    admin: TestClient, enqueued: list[ProcessingJob], tmp_path: Path
) -> None:
    _, video_id = new_video(admin)
    upload(admin, video_id, audio_bytes(tmp_path))
    enqueued.clear()
    with get_session_factory()() as session:
        jobs.reap_stale_jobs(session, now=datetime.now(UTC) + timedelta(hours=5))
        session.commit()
    assert latest_job(video_id).status == "QUEUED"


def test_transcribe_timeout_is_not_repeated(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from celery.exceptions import SoftTimeLimitExceeded

    class SlowEngine(FakeEngine):
        def transcribe(
            self, audio: Path, *, language: str | None, on_progress: Any = None, glossary: Any = ()
        ) -> TranscriptResult:
            raise SoftTimeLimitExceeded

    monkeypatch.setattr(media_tasks, "build_engine", SlowEngine)
    _, video_id = new_video(admin)
    upload(admin, video_id, audio_bytes(tmp_path))
    job = enqueued.pop(0)
    run_job(FakeTask(), str(job.id), media_tasks.extract_audio_work)
    transcribe = enqueued.pop(0)
    run_job(FakeTask(), str(transcribe.id), media_tasks.transcribe_work, retry_on_timeout=False)
    assert latest_job(video_id).status == "FAILED"
    assert video_status(video_id) == "FAILED"


# Link direto


def test_direct_url_downloads_and_transcribes(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    engine: FakeEngine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content = audio_bytes(tmp_path)
    url = "https://acervo.example/fabula.mp3?x=1"

    def fake_download(
        _: str, target: Path, *, max_bytes: int, on_progress: Callable[[float], None]
    ) -> tuple[str, int]:
        target.write_bytes(content)
        on_progress(1.0)
        from clipforge_storage import sha256_of

        return sha256_of(target), len(content)

    monkeypatch.setattr(fetching, "download", fake_download)
    _, video_id = new_video(admin)
    response = admin.post(f"{VIDEOS}/{video_id}/asset-url", json={"url": url})
    assert response.status_code == 202, response.text
    assert video_status(video_id) == "DOWNLOADING"
    run_sent(enqueued)
    assert video_status(video_id) == "TRANSCRIBED"
    original = next(item for item in assets_of(video_id) if item.kind == "original")
    assert original.acquisition_method == "direct_url"
    assert original.acquired_from == url
    assert original.storage_key.endswith(".mp3")


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=1Dt8hsaEQE4",
        "https://youtu.be/1Dt8hsaEQE4",
        "https://usuario:senha@acervo.example/a.mp4",
    ],
)
def test_direct_url_refuses_youtube_and_credentials(
    admin: TestClient, enqueued: list[ProcessingJob], url: str
) -> None:
    _, video_id = new_video(admin)
    assert admin.post(f"{VIDEOS}/{video_id}/asset-url", json={"url": url}).status_code == 422
    assert enqueued == []
    assert video_status(video_id) == "AWAITING_ASSET"


def test_direct_url_failure_returns_video_for_another_try(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def fail(*_: Any, **__: Any) -> tuple[str, int]:
        raise fetching.CatalogPermanentError("O servidor recusou o download (HTTP 403).")

    monkeypatch.setattr(fetching, "download", fail)
    _, video_id = new_video(admin)
    admin.post(f"{VIDEOS}/{video_id}/asset-url", json={"url": "https://acervo.example/a.mp4"})
    run_sent(enqueued)
    assert video_status(video_id) == "FAILED"
    assert admin.post(f"{VIDEOS}/{video_id}/retry").json() == {"job_id": None}
    assert video_status(video_id) == "AWAITING_ASSET"


def test_transient_download_error_asks_for_a_retry(
    admin: TestClient, enqueued: list[ProcessingJob], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: Any, **__: Any) -> tuple[str, int]:
        raise CatalogTransientError("caiu")

    monkeypatch.setattr(fetching, "download", fail)
    _, video_id = new_video(admin)
    admin.post(f"{VIDEOS}/{video_id}/asset-url", json={"url": "https://acervo.example/a.mp4"})
    job = enqueued.pop(0)
    with pytest.raises(RuntimeError, match="retry"):
        run_job(FakeTask(), str(job.id), media_tasks.download_work)
    assert latest_job(video_id).status == "RETRYING"
    assert video_status(video_id) == "DOWNLOADING"


# Papéis e leitura


def test_reviewer_reads_but_cannot_change(
    admin: TestClient,
    login: Callable[..., TestClient],
    enqueued: list[ProcessingJob],
    tmp_path: Path,
) -> None:
    source, video_id = new_video(admin)
    reviewer = login(UserRole.REVIEWER)
    assert upload(reviewer, video_id, audio_bytes(tmp_path)).status_code == 403
    assert (
        reviewer.post(
            f"{VIDEOS}/{video_id}/asset-url", json={"url": "https://acervo.example/a.mp4"}
        ).status_code
        == 403
    )
    assert reviewer.post(f"{VIDEOS}/{video_id}/retry").status_code == 403
    assert reviewer.post(f"{SOURCES}/{source}/videos", json={"title": "x"}).status_code == 403
    assert reviewer.get(f"{VIDEOS}/{video_id}/assets").status_code == 200
    assert reviewer.get("/api/v1/discovery/storage").status_code == 200


def test_transcript_404_until_it_exists(admin: TestClient) -> None:
    _, video_id = new_video(admin)
    assert admin.get(f"{VIDEOS}/{video_id}/transcript").status_code == 404
    assert admin.get(f"{VIDEOS}/{uuid.uuid4()}/transcript").status_code == 404
    assert admin.get(f"{VIDEOS}/{uuid.uuid4()}/assets").status_code == 404


def test_transcript_pagination(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    segments = tuple(
        TranscriptSegmentData(index * 1000, index * 1000 + 500, f"trecho {index}", 0.9, ())
        for index in range(5)
    )
    monkeypatch.setattr(media_tasks, "build_engine", lambda: FakeEngine(segments))
    _, video_id = new_video(admin)
    upload(admin, video_id, audio_bytes(tmp_path))
    run_sent(enqueued)
    page = admin.get(f"{VIDEOS}/{video_id}/transcript", params={"limit": 2, "offset": 2}).json()
    assert page["total_segments"] == 5
    assert [item["text"] for item in page["segments"]] == ["trecho 2", "trecho 3"]


def test_manual_videos_are_ignored_by_metadata_refresh_and_purge(
    admin: TestClient,
) -> None:
    """O ID de um vídeo de acervo não existe no YouTube, e os dados não vieram da API."""
    _, video_id = new_video(admin)
    now = datetime.now(UTC) + timedelta(days=400)
    with get_session_factory()() as session:
        discovery.refresh_metadata(session, None, now=now)
    assert get_row(video_id).title == "Entrevista"
    with get_session_factory()() as session:
        due = session.scalars(discovery._videos_due_query(now)).all()
    assert uuid.UUID(video_id) not in {item.id for item in due}


def test_database_refuses_invalid_segment_times(admin: TestClient) -> None:
    from sqlalchemy.exc import IntegrityError

    _, video_id = new_video(admin)
    with get_session_factory()() as session:
        transcript = Transcript(
            source_video_id=uuid.UUID(video_id), engine="x", model="y", language="pt"
        )
        session.add(transcript)
        session.flush()
        session.add(
            TranscriptSegment(
                transcript_id=transcript.id, seq=0, start_ms=10, end_ms=10, text="a", words=[]
            )
        )
        with pytest.raises(IntegrityError, match="end_after_start"):
            session.flush()
        session.rollback()


# Prioridade na fila de mídia


def set_relevance(video_id: str, score: int | None) -> None:
    with get_session_factory()() as session, session.begin():
        session.execute(
            update(SourceVideo)
            .where(SourceVideo.id == uuid.UUID(video_id))
            .values(relevance_score=score)
        )


def job_priorities(video_id: str) -> dict[str, int]:
    with get_session_factory()() as session:
        rows = session.scalars(
            select(ProcessingJob).where(ProcessingJob.entity_id == video_id)
        ).all()
        return {job.job_type: job.priority for job in rows}


@pytest.mark.parametrize(("score", "priority"), [(92, 0), (None, 5), (15, 8)])
def test_relevance_sets_the_priority_of_every_media_job(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    engine: FakeEngine,
    tmp_path: Path,
    score: int | None,
    priority: int,
) -> None:
    _, video_id = new_video(admin)
    set_relevance(video_id, score)
    assert upload(admin, video_id, audio_bytes(tmp_path)).status_code == 202
    assert enqueued[0].priority == priority
    run_sent(enqueued)
    assert job_priorities(video_id) == {
        media.EXTRACT_AUDIO_JOB: priority,
        media.TRANSCRIBE_JOB: priority,
        clip_selection.SELECT_CLIPS_JOB: priority,
    }


# Progresso


def test_progress_is_recorded_only_while_the_job_runs(admin: TestClient) -> None:
    _, video_id = new_video(admin)
    with get_session_factory()() as session:
        job = jobs.create_job(
            session,
            job_type="teste.progresso",
            queue="default",
            idempotency_key=f"teste.progresso:{uuid.uuid4()}",
            timeout_seconds=60,
            max_attempts=1,
            entity_type="video",
            entity_id=video_id,
        )
        assert job is not None
        session.commit()
        job_id = job.id

    clock = iter([0.0, 1.0, 10.0, 20.0])
    report = jobs.ProgressReporter(job_id, clock=lambda: next(clock))
    report(0.3)
    assert job_row(job_id).progress is None  # Na fila: nada é gravado.

    with get_session_factory()() as session:
        session.execute(
            update(ProcessingJob).where(ProcessingJob.id == job_id).values(status="RUNNING")
        )
        session.commit()
    report(0.4)  # Dentro do intervalo mínimo: ignorado.
    assert job_row(job_id).progress is None
    report(0.5)
    assert job_row(job_id).progress == 0.5
    report(7.0)  # Fora da escala: limitado a 1.
    assert job_row(job_id).progress == 1.0


def job_row(job_id: uuid.UUID) -> ProcessingJob:
    with get_session_factory()() as session:
        job = session.get(ProcessingJob, job_id)
        assert job is not None
        return job


# Origem


def test_short_file_is_refused_as_not_a_full_episode(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    engine: FakeEngine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SOURCE_MIN_DURATION_MINUTES", "1")
    get_settings.cache_clear()
    _, video_id = new_video(admin)
    assert upload(admin, video_id, audio_bytes(tmp_path)).status_code == 202
    run_sent(enqueued)
    job = latest_job(video_id)
    assert job.job_type == media.EXTRACT_AUDIO_JOB
    assert job.status == "FAILED"
    assert "episódio completo" in (job.error_message or "")
    assert video_status(video_id) == "FAILED"
    assert engine.calls == []


def test_profile_glossary_reaches_the_transcription(
    admin: TestClient, enqueued: list[ProcessingJob], engine: FakeEngine, tmp_path: Path
) -> None:
    created = admin.post(
        "/api/v1/channel-profiles",
        json={
            "name": f"Glossário {uuid.uuid4().hex[:6]}",
            "niche": "espiritualidade",
            "glossary": ["Chico Xavier", "Allan Kardec"],
        },
    )
    assert created.status_code == 201, created.text
    source = admin.post(
        SOURCES,
        json={
            "name": "Acervo",
            "url": f"https://acervo.example/{uuid.uuid4().hex}",
            "category": "SPIRITUALITY",
            "channel_profile_id": created.json()["id"],
        },
    ).json()["id"]
    admin.post(
        f"{SOURCES}/{source}/permissions",
        json={
            "status": "AUTHORIZED",
            "license_type": "OWN_CONTENT",
            "permission_reference": REFERENCE,
        },
    )
    _, video_id = new_video(admin, source)
    assert upload(admin, video_id, audio_bytes(tmp_path)).status_code == 202
    run_sent(enqueued)
    assert engine.glossaries == [["Chico Xavier", "Allan Kardec"]]
