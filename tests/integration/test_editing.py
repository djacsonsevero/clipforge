"""Editor de ponta a ponta, com FFmpeg real e um modelo de linguagem falso (docs/adr/0011)."""

import subprocess
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from clipforge_core.config import get_settings
from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.editing import INTRO_MS, OUTRO_MS
from clipforge_core.domain.enums import UserRole
from clipforge_core.domain.transcript import TranscriptResult
from clipforge_core.models import ChannelProfile, Clip, ProcessingJob
from clipforge_core.services import clip_selection, editing, jobs, media
from clipforge_worker.runner import run_job
from clipforge_worker.tasks import ai as ai_tasks
from clipforge_worker.tasks import editing as editing_tasks
from clipforge_worker.tasks import media as media_tasks
from tests.integration.test_clip_selection import (
    GOOD,
    SENTENCES,
    FakeLLM,
    FakeTask,
    new_source,
    segments_for,
)

pytestmark = pytest.mark.integration

VIDEOS = "/api/v1/discovery/videos"
SOURCES = "/api/v1/sources"
PROFILES = "/api/v1/channel-profiles"
# Três frases, uma pausa de 4 s e mais três: o editor deve encurtar a pausa para 0,6 s.
PAUSE_START_MS = 15_150
SECOND_PART_MS = PAUSE_START_MS + 4_000
SEGMENTS = segments_for(SENTENCES[:3]) + segments_for(SENTENCES[3:], start_ms=SECOND_PART_MS)


class SegmentsEngine:
    name = "falso"
    model = "teste"

    def transcribe(
        self, audio: Path, *, language: str | None, on_progress: Any = None, glossary: Any = ()
    ) -> Any:
        return TranscriptResult(language="pt", segments=SEGMENTS)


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
def pipeline(monkeypatch: pytest.MonkeyPatch) -> FakeLLM:
    monkeypatch.setattr(media_tasks, "build_engine", SegmentsEngine)
    fake = FakeLLM(lambda _: {"candidates": [GOOD]})
    monkeypatch.setattr(ai_tasks, "build_provider", lambda: fake)
    return fake


WORKS = {
    media.EXTRACT_AUDIO_JOB: media_tasks.extract_audio_work,
    media.TRANSCRIBE_JOB: media_tasks.transcribe_work,
    clip_selection.SELECT_CLIPS_JOB: ai_tasks.select_clips_work,
    editing.RENDER_CLIP_JOB: editing_tasks.render_clip_work,
}


def run_all(sent: list[ProcessingJob]) -> None:
    while sent:
        job = sent.pop(0)
        run_job(FakeTask(), str(job.id), WORKS[job.job_type])


def tone(tmp_path: Path, seconds: int) -> bytes:
    path = tmp_path / f"tom-{uuid.uuid4().hex}.mp3"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={300 + uuid.uuid4().int % 400}:duration={seconds}",
            "-y",
            str(path),
        ],
        check=True,
        timeout=60,
    )
    content = path.read_bytes()
    path.unlink()
    return content


def branded_profile(client: TestClient) -> str:
    response = client.post(
        PROFILES,
        json={"name": f"Marca {uuid.uuid4().hex[:6]}", "niche": "relatos", "is_default": True},
    )
    assert response.status_code == 201, response.text
    profile_id = response.json()["id"]
    with get_session_factory()() as session:
        session.execute(
            update(ChannelProfile)
            .where(ChannelProfile.id == uuid.UUID(profile_id))
            .values(
                brand_colors={"background": "#14112B", "accent": "#E8C26A"},
                brand_icon="entre-planos/icone.svg",
            )
        )
        session.commit()
    return str(profile_id)


def analyzed_candidate(
    client: TestClient, sent: list[ProcessingJob], tmp_path: Path
) -> tuple[str, str]:
    source_id = new_source(client)
    created = client.post(f"{SOURCES}/{source_id}/videos", json={"title": "Relatos de domingo"})
    video_id = created.json()["id"]
    uploaded = client.put(
        f"{VIDEOS}/{video_id}/asset", params={"filename": "ep.mp3"}, content=tone(tmp_path, 40)
    )
    assert uploaded.status_code == 202, uploaded.text
    run_all(sent)
    [candidate] = client.get(f"{VIDEOS}/{video_id}/candidates").json()["items"]
    assert candidate["status"] == "PROPOSED"
    return video_id, candidate["id"]


def clip_row(clip_id: str) -> Clip:
    with get_session_factory()() as session:
        clip = session.get(Clip, uuid.UUID(clip_id))
        assert clip is not None
        return clip


def test_candidate_becomes_a_branded_video_with_silence_removed(
    admin: TestClient, enqueued: list[ProcessingJob], pipeline: FakeLLM, tmp_path: Path
) -> None:
    branded_profile(admin)
    _, candidate_id = analyzed_candidate(admin, enqueued, tmp_path)

    response = admin.post(f"/api/v1/discovery/candidates/{candidate_id}/render")
    assert response.status_code == 202, response.text
    clip_id = response.json()["clip_id"]
    [job] = enqueued
    assert job.queue == "media"
    run_all(enqueued)

    clip = clip_row(clip_id)
    assert clip.status == "READY_FOR_REVIEW", clip.rejection_reason
    assert (clip.width, clip.height) == (1920, 1080)
    assert clip.qc_report is not None
    assert clip.qc_report["passed"], clip.qc_report["problems"]
    assert clip.qc_report["integrated_lufs"] == pytest.approx(-14, abs=1.5)
    # A pausa de 4 s virou 0,6 s; abertura e encerramento entram na conta.
    span_ms = SEGMENTS[-1].words[-1].end_ms + 300
    expected = INTRO_MS + span_ms - 3_400 + OUTRO_MS
    assert clip.duration_ms == pytest.approx(expected, abs=1_500)
    assert clip.render_settings is not None
    assert clip.render_settings["removed_ms"] == 3_400
    # Capítulos no tempo do vídeo final: o segundo andou a abertura e perdeu a pausa.
    titles = [(item["title"], item["start_ms"]) for item in clip.chapters]
    assert titles[0] == ("A manhã de domingo", 0)
    assert titles[1] == ("A reação", INTRO_MS + PAUSE_START_MS + 300 + 300)

    listed = admin.get("/api/v1/clips").json()
    item = next(entry for entry in listed if entry["id"] == clip_id)
    assert item["has_file"] is True
    assert item["chapters_text"].splitlines()[0] == "0:00 A manhã de domingo"
    assert item["last_job"]["progress"] == 1.0

    partial = admin.get(f"/api/v1/clips/{clip_id}/video", headers={"Range": "bytes=0-99"})
    assert partial.status_code == 206
    assert len(partial.content) == 100
    download = admin.get(f"/api/v1/clips/{clip_id}/video", params={"download": "true"})
    assert download.status_code == 200
    assert download.headers["content-disposition"].startswith("attachment")
    assert download.content[4:8] == b"ftyp"

    vtt = admin.get(f"/api/v1/clips/{clip_id}/captions.vtt")
    assert vtt.status_code == 200
    assert vtt.text.startswith("WEBVTT")
    srt = admin.get(f"/api/v1/clips/{clip_id}/captions.srt", params={"download": "true"}).text
    first_cue = srt.split("\n\n")[0].splitlines()
    # A primeira fala começa depois da abertura de 7 s.
    assert first_cue[1].startswith("00:00:07,")
    assert "Ninguém esperava" in srt
    assert item["has_captions"] is True

    assert item["title_options"] == [
        "A decisão que mudou o bairro",
        "Um pastor, uma decisão e um bairro transformado",
    ]
    description = item["description"]
    assert "Capítulos:\n0:00 A manhã de domingo" in description
    assert "Trecho do episódio “Relatos de domingo”" in description
    assert "Episódio completo: https://acervo.example/" in description
    assert "conteúdo próprio" in description.casefold()
    assert item["authenticity"]["score"] == 100
    assert item["has_thumbnail"] is True
    assert item["thumbnail_text"] == "A decisão que mudou tudo"
    cover = admin.get(f"/api/v1/clips/{clip_id}/thumbnail.jpg")
    assert cover.status_code == 200
    assert cover.headers["content-type"] == "image/jpeg"
    assert cover.content[:2] == bytes([0xFF, 0xD8])
    assert len(cover.content) < 2 * 1024 * 1024

    labels = admin.get("/api/v1/jobs", params={"entity_id": clip_id}).json()["items"]
    assert labels[0]["entity_label"] == clip.title


def test_render_rules(
    admin: TestClient,
    login: Callable[..., TestClient],
    enqueued: list[ProcessingJob],
    pipeline: FakeLLM,
    tmp_path: Path,
) -> None:
    _, candidate_id = analyzed_candidate(admin, enqueued, tmp_path)
    reviewer = login(UserRole.REVIEWER)
    assert reviewer.post(f"/api/v1/discovery/candidates/{candidate_id}/render").status_code == 403

    first = admin.post(f"/api/v1/discovery/candidates/{candidate_id}/render")
    assert first.status_code == 202
    # Já está sendo gerado: um segundo pedido seria trabalho dobrado.
    assert admin.post(f"/api/v1/discovery/candidates/{candidate_id}/render").status_code == 409
    [job] = enqueued
    enqueued.clear()
    with get_session_factory()() as session:
        stored = session.get(ProcessingJob, job.id)
        assert stored is not None
        jobs.fail_job(session, stored, "RenderError", "falhou")
        session.commit()
    assert clip_row(first.json()["clip_id"]).status == "FAILED"

    again = admin.post(f"/api/v1/discovery/candidates/{candidate_id}/render")
    assert again.status_code == 202
    assert again.json()["clip_id"] == first.json()["clip_id"]
    assert clip_row(again.json()["clip_id"]).version == 2
    assert admin.post(f"/api/v1/discovery/candidates/{uuid.uuid4()}/render").status_code == 404


def test_review_approves_or_rejects_with_audit(
    admin: TestClient,
    login: Callable[..., TestClient],
    enqueued: list[ProcessingJob],
    pipeline: FakeLLM,
    tmp_path: Path,
) -> None:
    _, candidate_id = analyzed_candidate(admin, enqueued, tmp_path)
    clip_id = admin.post(f"/api/v1/discovery/candidates/{candidate_id}/render").json()["clip_id"]
    run_all(enqueued)
    assert clip_row(clip_id).status == "READY_FOR_REVIEW"

    reviewer = login(UserRole.REVIEWER)
    approve = f"/api/v1/clips/{clip_id}/approve"
    assert reviewer.post(approve, json={"title": "x" * 101, "description": "d"}).status_code == 422
    assert reviewer.post(f"/api/v1/clips/{clip_id}/reject", json={"reason": ""}).status_code == 422
    response = reviewer.post(
        approve,
        json={
            "title": "  Um pastor,   uma decisão  ",
            "description": "Descrição revisada.",
            "contains_synthetic_media": True,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "APPROVED"
    assert body["title"] == "Um pastor, uma decisão"
    assert body["contains_synthetic_media"] is True
    assert body["reviewed_at"] is not None
    # Já aprovado: nem nova aprovação, nem nova renderização.
    assert reviewer.post(approve, json={"title": "t", "description": "d"}).status_code == 409
    assert admin.post(f"/api/v1/discovery/candidates/{candidate_id}/render").status_code == 409
    events = admin.get("/api/v1/audit", params={"entity_id": clip_id}).json()["items"]
    assert "clip.approved" in {event["action"] for event in events}
