"""Seleção de cortes contra o banco real, com um modelo de linguagem falso (docs/adr/0009)."""

import uuid
from collections.abc import Callable, Iterator
from decimal import Decimal
from functools import partial
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

from clipforge_core.config import get_settings
from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.clips import split_blocks
from clipforge_core.domain.enums import LlmCallStatus, UserRole, VideoStatus
from clipforge_core.domain.llm import LLMRequest, LLMResponse
from clipforge_core.domain.transcript import (
    TranscriptResult,
    TranscriptSegmentData,
    TranscriptWord,
)
from clipforge_core.models import ClipCandidate, LlmCall, ProcessingJob, SourceVideo
from clipforge_core.services import clip_selection, jobs, media
from clipforge_worker.runner import run_job
from clipforge_worker.tasks import ai as ai_tasks

pytestmark = pytest.mark.integration

SOURCES = "/api/v1/sources"
VIDEOS = "/api/v1/discovery/videos"
PROFILES = "/api/v1/channel-profiles"
REFERENCE = "https://example.com/licenca"

SENTENCES = [
    "Ninguém esperava o que aconteceu naquela manhã de domingo na cidade.",
    "O pastor subiu ao púlpito e anunciou uma decisão muito difícil.",
    "Ele disse que a igreja ia abrir as portas para todos.",
    "Os fiéis ficaram em silêncio por alguns segundos antes de reagir.",
    "Então uma senhora levantou e começou a aplaudir sem parar ali.",
    "No fim todos choraram juntos e a decisão mudou o bairro.",
]
GOOD = {
    "moment_type": "STORY",
    "title": "A decisão que mudou o bairro",
    "summary": "Um pastor abre a igreja a todos, e o bairro nunca mais foi o mesmo.",
    "thumbnail_text": "A decisão que mudou tudo",
    "thumbnail_keyword": "decisão",
    "title_options": [
        "Um pastor, uma decisão e um bairro transformado",
        "a decisão que mudou o bairro",
    ],
    "start_quote": "Ninguém esperava o que aconteceu",
    "end_quote": "a decisão mudou o bairro",
    "chapters": [
        {"title": "A manhã de domingo", "quote": "Ninguém esperava o que aconteceu naquela"},
        {"title": "A reação", "quote": "Os fiéis ficaram em silêncio por"},
        {"title": "Capítulo inventado", "quote": "uma frase que ninguém disse aqui"},
    ],
    "reason": "história com começo, meio e fim",
    "scores": {"semantic": 90, "retention": 85, "completeness": 90, "emotional": 80},
    "claims": [{"text": "a igreja ia abrir as portas para todos", "kind": "FACT"}],
    "sensitivity": [],
}
# O modelo "melhorou" a frase: a citação não confere e o candidato não pode existir.
PARAPHRASED = {**GOOD, "start_quote": "Ninguém imaginava o que houve naquela manhã"}


class FakeLLM:
    name = "falso"

    def __init__(self, answer: Callable[[LLMRequest], dict[str, Any] | None]) -> None:
        self.answer = answer
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        data = self.answer(request)
        return LLMResponse(
            provider=self.name,
            model=request.model,
            status=LlmCallStatus.SUCCEEDED if data is not None else LlmCallStatus.REFUSED,
            data=data,
            input_tokens=1000,
            output_tokens=200,
            cost_usd=Decimal("0.001000"),
        )


class FakeTask:
    def __init__(self) -> None:
        self.request = SimpleNamespace(id=str(uuid.uuid4()))

    def retry(self, *, countdown: float, max_retries: int | None) -> Exception:
        return RuntimeError(f"retry em {countdown}")


@pytest.fixture
def admin(login: Callable[..., TestClient]) -> TestClient:
    return login(UserRole.ADMIN)


@pytest.fixture
def enqueued(monkeypatch: pytest.MonkeyPatch) -> list[ProcessingJob]:
    sent: list[ProcessingJob] = []
    monkeypatch.setattr(jobs, "enqueue", sent.append)
    return sent


@pytest.fixture
def llm(monkeypatch: pytest.MonkeyPatch) -> FakeLLM:
    fake = FakeLLM(lambda _: {"candidates": [GOOD, PARAPHRASED]})
    monkeypatch.setattr(ai_tasks, "build_provider", lambda: fake)
    return fake


@pytest.fixture
def settings_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str, str], None]]:
    def _set(name: str, value: str) -> None:
        monkeypatch.setenv(name, value)
        get_settings.cache_clear()

    yield _set
    monkeypatch.undo()
    get_settings.cache_clear()


def new_source(client: TestClient, profile_id: str | None = None) -> str:
    response = client.post(
        SOURCES,
        json={
            "name": "Acervo",
            "url": f"https://acervo.example/{uuid.uuid4().hex}",
            "category": "RELIGION",
            "channel_profile_id": profile_id,
        },
    )
    assert response.status_code == 201, response.text
    source_id = response.json()["id"]
    saved = client.post(
        f"{SOURCES}/{source_id}/permissions",
        json={
            "status": "AUTHORIZED",
            "license_type": "OWN_CONTENT",
            "permission_reference": REFERENCE,
        },
    )
    assert saved.status_code == 201, saved.text
    return str(source_id)


def segments_for(sentences: list[str], *, start_ms: int = 0) -> tuple[TranscriptSegmentData, ...]:
    """400 ms por palavra e 1 s de pausa entre frases, como uma fala calma."""
    clock = start_ms
    segments = []
    for sentence in sentences:
        words = []
        for word in sentence.split():
            words.append(TranscriptWord(clock, clock + 350, word, 0.9))
            clock += 400
        segments.append(
            TranscriptSegmentData(
                start_ms=words[0].start_ms,
                end_ms=words[-1].end_ms,
                text=sentence,
                confidence=0.9,
                words=tuple(words),
            )
        )
        clock += 1000
    return tuple(segments)


def transcribed_video(
    client: TestClient,
    *,
    source_id: str | None = None,
    segments: tuple[TranscriptSegmentData, ...] | None = None,
) -> str:
    """Um vídeo já transcrito. O título único evita reaproveitar o cache de outro teste."""
    source = source_id or new_source(client)
    response = client.post(
        f"{SOURCES}/{source}/videos", json={"title": f"Culto {uuid.uuid4().hex[:8]}"}
    )
    assert response.status_code == 201, response.text
    video_id = uuid.UUID(response.json()["id"])
    with get_session_factory()() as session:
        session.execute(
            update(SourceVideo)
            .where(SourceVideo.id == video_id)
            .values(processing_status=VideoStatus.TRANSCRIBING.value)
        )
        media.save_transcript(
            session,
            video_id,
            TranscriptResult(language="pt", segments=segments or segments_for(SENTENCES)),
            engine="falso",
            model="teste",
            processing_seconds=1,
        )
        session.commit()
    return str(video_id)


def analyze(client: TestClient, video_id: str, sent: list[ProcessingJob]) -> ProcessingJob:
    response = client.post(f"{VIDEOS}/{video_id}/analyze")
    assert response.status_code == 202, response.text
    job = sent.pop()
    assert str(job.id) == response.json()["job_id"]
    run_job(FakeTask(), str(job.id), ai_tasks.select_clips_work)
    return job_row(job.id)


def job_row(job_id: uuid.UUID) -> ProcessingJob:
    with get_session_factory()() as session:
        job = session.get(ProcessingJob, job_id)
        assert job is not None
        return job


def video_status(video_id: str) -> str:
    with get_session_factory()() as session:
        video = session.get(SourceVideo, uuid.UUID(video_id))
        assert video is not None
        return video.processing_status


# Caminho completo


def test_selection_turns_a_transcript_into_verified_candidates(
    admin: TestClient, enqueued: list[ProcessingJob], llm: FakeLLM
) -> None:
    video_id = transcribed_video(admin)
    job = analyze(admin, video_id, enqueued)

    assert job.status == "SUCCEEDED", job.error_message
    assert video_status(video_id) == "CANDIDATES_FOUND"
    assert job.result is not None
    assert job.result["suggested"] == 2
    assert job.result["proposed"] == 1
    assert job.result["rejected"] == {"QUOTE_NOT_FOUND": 1}
    assert job.result["llm_calls"] == 1

    body = admin.get(f"{VIDEOS}/{video_id}/candidates").json()
    assert body["last_job"]["id"] == str(job.id)
    [candidate] = body["items"]
    assert candidate["status"] == "PROPOSED"
    assert candidate["start_ms"] == 0
    # O fim sai da última palavra transcrita, mais a folga; nunca da resposta do modelo.
    assert candidate["end_ms"] == 31_000 + 350 + 300
    assert candidate["transcript_text"].startswith("Ninguém esperava")
    assert candidate["claims"] == [
        {
            "text": "a igreja ia abrir as portas para todos",
            "kind": "UNVERIFIED",
            "declared_as": "FACT",
        }
    ]
    assert candidate["requires_review"] is False
    assert candidate["hook"] == "Ninguém esperava o que aconteceu"
    assert candidate["suggested_title"] == "A decisão que mudou o bairro"
    assert candidate["summary"].startswith("Um pastor")
    # O capítulo inventado some; os conferidos ficam, com o tempo tirado das palavras.
    assert [(item["title"], item["start_ms"]) for item in candidate["chapters"]] == [
        ("A manhã de domingo", 0),
        ("A reação", 3 * 5400 - candidate["start_ms"]),
    ]

    with get_session_factory()() as session:
        call = session.scalar(select(LlmCall).where(LlmCall.job_id == job.id))
        assert call is not None
        assert call.purpose == "select_clips"
        assert call.cost_usd == Decimal("0.001000")
    request = llm.requests[0]
    assert "<transcricao>" in request.user
    assert "Ninguém esperava" in request.user
    assert request.model == get_settings().llm_model


def test_new_analysis_supersedes_old_candidates_and_reuses_the_cache(
    admin: TestClient, enqueued: list[ProcessingJob], llm: FakeLLM
) -> None:
    video_id = transcribed_video(admin)
    analyze(admin, video_id, enqueued)
    second = analyze(admin, video_id, enqueued)

    assert second.status == "SUCCEEDED"
    assert second.result is not None
    assert second.result["cache_hits"] == 1
    assert second.result["llm_calls"] == 0
    assert len(llm.requests) == 1
    assert len(admin.get(f"{VIDEOS}/{video_id}/candidates").json()["items"]) == 1
    with get_session_factory()() as session:
        rows = session.scalars(
            select(ClipCandidate).where(ClipCandidate.source_video_id == uuid.UUID(video_id))
        ).all()
        assert len(rows) == 2
        assert sum(row.superseded_at is not None for row in rows) == 1


@pytest.mark.parametrize(
    ("category", "status", "review"),
    [("GRAPHIC_VIOLENCE", "PROPOSED", True), ("SEXUAL_CONTENT_MINORS", "BLOCKED", True)],
)
def test_sensitive_categories_follow_the_policy(
    category: str,
    status: str,
    review: bool,
    admin: TestClient,
    enqueued: list[ProcessingJob],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLLM(lambda _: {"candidates": [{**GOOD, "sensitivity": [category]}]})
    monkeypatch.setattr(ai_tasks, "build_provider", lambda: fake)
    video_id = transcribed_video(admin)
    analyze(admin, video_id, enqueued)

    [candidate] = admin.get(f"{VIDEOS}/{video_id}/candidates").json()["items"]
    assert candidate["status"] == status
    assert candidate["requires_review"] is review
    assert candidate["sensitivity_flags"] == [category]


def test_refused_block_produces_no_candidates(
    admin: TestClient, enqueued: list[ProcessingJob], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeLLM(lambda _: None)
    monkeypatch.setattr(ai_tasks, "build_provider", lambda: fake)
    video_id = transcribed_video(admin)
    job = analyze(admin, video_id, enqueued)
    assert job.status == "SUCCEEDED"
    assert job.result is not None
    assert job.result["refused_blocks"] == 1
    assert admin.get(f"{VIDEOS}/{video_id}/candidates").json()["items"] == []
    assert video_status(video_id) == "CANDIDATES_FOUND"


# Perfil de canal


def new_profile(client: TestClient, **fields: Any) -> dict[str, Any]:
    payload = {
        "name": f"Perfil {uuid.uuid4().hex[:8]}",
        "niche": "pregações e testemunhos",
        "audience": "jovens evangélicos",
        "tone": "acolhedor",
        "glossary": ["Pr. Lucas", " Pr. Lucas ", ""],
        "avoid_topics": ["política partidária"],
        "posting_times": ["19:00", "08:30"],
    }
    payload.update(fields)
    response = client.post(PROFILES, json=payload)
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_source_profile_reaches_the_prompt(
    admin: TestClient, enqueued: list[ProcessingJob], llm: FakeLLM
) -> None:
    profile = new_profile(admin)
    assert profile["glossary"] == ["Pr. Lucas"]
    assert profile["posting_times"] == ["08:30", "19:00"]
    source_id = new_source(admin, profile["id"])
    assert admin.get(f"{SOURCES}/{source_id}").json()["channel_profile_id"] == profile["id"]
    video_id = transcribed_video(admin, source_id=source_id)
    analyze(admin, video_id, enqueued)

    system = llm.requests[-1].system
    assert profile["name"] in system
    assert "pregações e testemunhos" in system
    assert "política partidária" in system
    [candidate] = admin.get(f"{VIDEOS}/{video_id}/candidates").json()["items"]
    assert candidate["channel_profile_id"] == profile["id"]


def test_profile_rules(admin: TestClient, login: Callable[..., TestClient]) -> None:
    first = new_profile(admin, is_default=True)
    second = new_profile(admin, is_default=True)
    listed = admin.get(PROFILES).json()
    defaults = [item["id"] for item in listed if item["is_default"]]
    assert defaults == [second["id"]]
    assert listed[0]["id"] == second["id"]

    duplicate = admin.post(PROFILES, json={"name": first["name"], "niche": "outro"})
    assert duplicate.status_code == 409
    invalid = admin.post(PROFILES, json={"name": "x", "niche": "y", "posting_times": ["25:00"]})
    assert invalid.status_code == 422

    updated = admin.put(
        f"{PROFILES}/{first['id']}", json={"name": first["name"], "niche": "louvor"}
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["niche"] == "louvor"
    assert admin.get(f"{PROFILES}/{uuid.uuid4()}").status_code == 404

    reviewer = login(UserRole.REVIEWER)
    assert reviewer.get(PROFILES).status_code == 200
    assert reviewer.post(PROFILES, json={"name": "r", "niche": "r"}).status_code == 403
    missing = admin.post(
        SOURCES,
        json={
            "name": "Sem perfil",
            "url": f"https://acervo.example/{uuid.uuid4().hex}",
            "category": "RELIGION",
            "channel_profile_id": str(uuid.uuid4()),
        },
    )
    assert missing.status_code == 404


# Política de conteúdo


def test_hard_block_policy_cannot_be_changed() -> None:
    with get_session_factory()() as session:
        with pytest.raises(DBAPIError, match="não pode ser alterado"):
            session.execute(
                text(
                    "UPDATE content_policies SET description = 'x' "
                    "WHERE category = 'SEXUAL_CONTENT_MINORS'"
                )
            )
        session.rollback()
        with pytest.raises(DBAPIError):
            session.execute(
                text("DELETE FROM content_policies WHERE category = 'SEXUAL_CONTENT_MINORS'")
            )
        session.rollback()
        # As demais categorias podem ser ajustadas.
        session.execute(
            text(
                "UPDATE content_policies SET description = description "
                "WHERE category = 'GRAPHIC_VIOLENCE'"
            )
        )
        session.rollback()


# Chave e orçamento


def test_without_api_key_the_video_waits_transcribed(
    admin: TestClient, enqueued: list[ProcessingJob], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ai_tasks, "build_provider", lambda: None)
    video_id = transcribed_video(admin)
    job = analyze(admin, video_id, enqueued)
    assert job.status == "SKIPPED"
    assert job.error_type == clip_selection.NOT_CONFIGURED_REASON
    assert video_status(video_id) == "TRANSCRIBED"

    with get_session_factory()() as session:
        assert clip_selection.dispatch_pending(session, llm_configured=False) == []
        created = clip_selection.dispatch_pending(session, llm_configured=True)
        session.commit()
        assert video_id in {job.entity_id for job in created}
        # A mesma hora não cria um segundo job para o mesmo vídeo.
        again = clip_selection.dispatch_pending(session, llm_configured=True)
        assert video_id not in {job.entity_id for job in again}
        session.rollback()


def test_exhausted_budget_pauses_and_resumes(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    llm: FakeLLM,
    settings_env: Callable[[str, str], None],
) -> None:
    video_id = transcribed_video(admin)
    settings_env("COST_LIMIT_DAILY_USD", "0")
    assert admin.get("/api/v1/ai/spend").json()["exhausted_reason"] is not None

    job = analyze(admin, video_id, enqueued)
    assert job.status == "SKIPPED"
    assert job.error_type == clip_selection.BUDGET_REASON
    assert job.result is not None
    assert "limite diário" in job.result["paused_message"]
    assert video_status(video_id) == "TRANSCRIBED"
    assert llm.requests == []
    with get_session_factory()() as session:
        assert clip_selection.dispatch_pending(session, llm_configured=True) == []

    settings_env("COST_LIMIT_DAILY_USD", "5")
    with get_session_factory()() as session:
        created = clip_selection.dispatch_pending(session, llm_configured=True)
        session.commit()
        resumed = next(job for job in created if job.entity_id == video_id)
    run_job(FakeTask(), str(resumed.id), ai_tasks.select_clips_work)
    assert video_status(video_id) == "CANDIDATES_FOUND"


def test_spend_reports_today_and_month(admin: TestClient) -> None:
    body = admin.get("/api/v1/ai/spend").json()
    assert Decimal(body["today_usd"]) >= 0
    assert Decimal(body["month_usd"]) >= Decimal(body["today_usd"])
    assert body["model"] == get_settings().llm_model
    assert "anthropic_api_key" not in body


# Vídeos longos


def test_long_video_is_triaged_by_the_cheap_model(
    admin: TestClient,
    enqueued: list[ProcessingJob],
    monkeypatch: pytest.MonkeyPatch,
    settings_env: Callable[[str, str], None],
) -> None:
    settings_env("ANALYSIS_MAX_BLOCKS", "1")
    filler = [f"Trecho {n} de uma fala longa sobre assuntos variados hoje." for n in range(60)]
    segments = segments_for(filler) + segments_for(SENTENCES, start_ms=600_000)
    # Janelas de 1 minuto no lugar das de 2 horas, para caber numa amostra pequena.
    small = partial(split_blocks, target_ms=60_000, overlap_ms=10_000)
    monkeypatch.setattr(clip_selection, "split_blocks", small)

    blocks = small(segments)
    # O último bloco com a história é o único que a contém inteira.
    best = max(block.index for block in blocks if "Ninguém esperava" in block.text)

    def answer(request: LLMRequest) -> dict[str, Any]:
        if request.purpose == "triage":
            return {
                "blocks": [
                    {"index": block.index, "interest": 95 if block.index == best else 10}
                    for block in blocks
                ]
            }
        return {"candidates": [GOOD]}

    fake = FakeLLM(answer)
    monkeypatch.setattr(ai_tasks, "build_provider", lambda: fake)
    video_id = transcribed_video(admin, segments=segments)
    job = analyze(admin, video_id, enqueued)

    assert job.status == "SUCCEEDED", job.error_message
    assert job.result is not None
    assert job.result["blocks"] >= 2
    assert job.result["blocks_analyzed"] == 1
    triage, selection = fake.requests
    assert triage.model == get_settings().llm_model_cheap
    assert "Ninguém esperava" in selection.user
    [candidate] = admin.get(f"{VIDEOS}/{video_id}/candidates").json()["items"]
    # A folga do início pode recuar alguns milissegundos para o silêncio anterior.
    assert candidate["start_ms"] >= 600_000 - 150


# Estados e permissões


def test_analysis_needs_a_transcribed_and_authorized_video(
    admin: TestClient, enqueued: list[ProcessingJob]
) -> None:
    source_id = new_source(admin)
    response = admin.post(f"{SOURCES}/{source_id}/videos", json={"title": "Sem áudio"})
    pending = response.json()["id"]
    assert admin.post(f"{VIDEOS}/{pending}/analyze").status_code == 409

    video_id = transcribed_video(admin, source_id=source_id)
    revoked = admin.post(
        f"{SOURCES}/{source_id}/permissions",
        json={"status": "REJECTED", "license_type": "OWN_CONTENT"},
    )
    assert revoked.status_code == 201, revoked.text
    assert admin.post(f"{VIDEOS}/{video_id}/analyze").status_code == 409
    assert enqueued == []


def test_reviewer_cannot_request_analysis(
    login: Callable[..., TestClient], admin: TestClient
) -> None:
    video_id = transcribed_video(admin)
    reviewer = login(UserRole.REVIEWER)
    assert reviewer.post(f"{VIDEOS}/{video_id}/analyze").status_code == 403
    assert reviewer.get(f"{VIDEOS}/{video_id}/candidates").status_code == 200


def test_failed_analysis_is_retried_without_transcribing_again(
    admin: TestClient, enqueued: list[ProcessingJob], monkeypatch: pytest.MonkeyPatch
) -> None:
    def crash(_: LLMRequest) -> dict[str, Any]:
        raise RuntimeError("falha inesperada")

    monkeypatch.setattr(ai_tasks, "build_provider", lambda: FakeLLM(crash))
    video_id = transcribed_video(admin)
    job = analyze(admin, video_id, enqueued)
    assert job.status == "FAILED"
    assert video_status(video_id) == "FAILED"

    response = admin.post(f"{VIDEOS}/{video_id}/retry")
    assert response.status_code == 202, response.text
    assert video_status(video_id) == "TRANSCRIBED"
    [retry] = enqueued
    assert retry.job_type == clip_selection.SELECT_CLIPS_JOB
