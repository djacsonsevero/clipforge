"""Discovery contra um banco real, com um catálogo falso no lugar da API do YouTube."""

import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from celery.exceptions import Retry, SoftTimeLimitExceeded
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from clipforge_core.config import get_settings
from clipforge_core.db.session import get_session_factory
from clipforge_core.domain.catalog import (
    CatalogPermanentError,
    CatalogTransientError,
    QuotaExhaustedError,
    VideoFacts,
)
from clipforge_core.domain.enums import JobStatus, PlatformLicense, UserRole
from clipforge_core.models import ApiQuotaUsage, ProcessingJob, ProcessingLog, SourceVideo
from clipforge_core.services import discovery, jobs, quota
from clipforge_worker import runner
from clipforge_worker.runner import WorkResult, run_job
from clipforge_worker.tasks import discovery as discovery_tasks

pytestmark = pytest.mark.integration

SOURCES = "/api/v1/sources"
VIDEOS = "/api/v1/discovery/videos"
REFERENCE = "https://example.com/licenca"
NOW = datetime(2026, 11, 1, 12, tzinfo=UTC)


def facts(video_id: str, **overrides: Any) -> VideoFacts:
    values: dict[str, Any] = {
        "video_id": video_id,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "title": f"Debate sobre a fé {video_id}",
        "description": "Uma conversa sobre religião.",
        "tags": ("fé",),
        "channel_id": "UC1",
        "channel_title": "Canal",
        "published_at": NOW - timedelta(days=1),
        "duration_seconds": 1800,
        "platform_license": PlatformLicense.CREATIVE_COMMONS,
        "licensed_content": False,
    }
    return VideoFacts(**{**values, **overrides})


class FakeCatalog:
    """Registra as chamadas, para os testes provarem quando a API não foi consultada."""

    def __init__(self, pages: list[list[str]], videos: dict[str, VideoFacts] | None = None) -> None:
        self.pages = pages
        self.videos = (
            videos
            if videos is not None
            else {video_id: facts(video_id) for page in pages for video_id in page}
        )
        self.list_calls = 0
        self.pages_served = 0
        self.fetched: list[str] = []

    def iter_video_id_pages(self, _: str) -> Iterator[list[str]]:
        self.list_calls += 1
        for page in self.pages:
            self.pages_served += 1
            yield page

    def get_videos(self, video_ids: list[str]) -> list[VideoFacts]:
        self.fetched.extend(video_ids)
        return [self.videos[item] for item in video_ids if item in self.videos]


@pytest.fixture
def admin(login: Callable[..., TestClient]) -> TestClient:
    return login(UserRole.ADMIN)


@pytest.fixture
def enqueued(monkeypatch: pytest.MonkeyPatch) -> list[ProcessingJob]:
    """Não envia nada à fila real: o worker da pilha usa outro banco."""
    sent: list[ProcessingJob] = []
    monkeypatch.setattr(jobs, "enqueue", sent.append)
    return sent


def new_source(client: TestClient, url: str | None = None, **permission: Any) -> str:
    response = client.post(
        SOURCES,
        json={
            "name": "Canal",
            "url": url or f"https://www.youtube.com/@canal{uuid.uuid4().hex[:12]}",
            "category": "RELIGION",
        },
    )
    assert response.status_code == 201, response.text
    source_id = response.json()["id"]
    if permission:
        body = {"status": "AUTHORIZED", "permission_reference": REFERENCE, **permission}
        saved = client.post(f"{SOURCES}/{source_id}/permissions", json=body)
        assert saved.status_code == 201, saved.text
    return source_id


def authorized_source(client: TestClient, license_type: str = "CC_BY") -> str:
    return new_source(client, license_type=license_type)


def run_discovery(source_id: str, catalog: FakeCatalog) -> discovery.DiscoveryResult:
    with get_session_factory()() as session:
        return discovery.discover_source(session, uuid.UUID(source_id), catalog, now=NOW)


def videos_of(source_id: str) -> list[SourceVideo]:
    with get_session_factory()() as session:
        return list(
            session.scalars(
                select(SourceVideo)
                .where(SourceVideo.source_id == uuid.UUID(source_id))
                .order_by(SourceVideo.source_video_id)
            )
        )


# Origem: só episódios completos dos canais originais (docs/adr/0010)


@pytest.fixture
def full_episodes_only(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("SOURCE_MIN_DURATION_MINUTES", "30")
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


@pytest.mark.usefixtures("full_episodes_only")
def test_cuts_and_short_videos_are_rejected(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    catalog = FakeCatalog(
        [["a", "b", "c", "d"]],
        {
            "a": facts("a"),
            "b": facts("b", title="A melhor resposta - CORTE"),
            "c": facts("c", duration_seconds=600),
            "d": facts("d", channel_title="Cortes do Canal"),
        },
    )
    result = run_discovery(source_id, catalog)
    assert (result.inserted, result.rejected) == (4, 3)
    by_id = {video.source_video_id: video for video in videos_of(source_id)}
    assert by_id["a"].processing_status == "AWAITING_ASSET"
    assert {key: by_id[key].rejection_reason for key in "bcd"} == {
        "b": "CUT_VIDEO",
        "c": "NOT_FULL_EPISODE",
        "d": "CUT_CHANNEL",
    }
    assert all(by_id[key].processing_status == "REJECTED" for key in "bcd")


@pytest.mark.parametrize(
    ("name", "url"),
    [
        ("Cortes do Flow", "https://www.youtube.com/@flowpodcast"),
        ("Flow", "https://www.youtube.com/@cortesdoflow"),
    ],
)
def test_cut_channel_cannot_be_a_source(admin: TestClient, name: str, url: str) -> None:
    response = admin.post(SOURCES, json={"name": name, "url": url, "category": "OTHER"})
    assert response.status_code == 422
    assert "canal de cortes" in response.json()["detail"]


def test_videos_can_be_filtered_by_age_and_ordered_by_views(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    now = datetime.now(UTC)
    catalog = FakeCatalog(
        [["novo", "medio", "velho"]],
        {
            "novo": facts("novo", published_at=now - timedelta(days=10), view_count=5_000),
            "medio": facts("medio", published_at=now - timedelta(days=120), view_count=90_000),
            "velho": facts("velho", published_at=now - timedelta(days=400), view_count=900_000),
        },
    )
    run_discovery(source_id, catalog)

    def listed(**params: Any) -> list[str]:
        response = admin.get(VIDEOS, params={"source_id": source_id, **params})
        assert response.status_code == 200, response.text
        return [item["source_video_id"] for item in response.json()["items"]]

    assert listed(order="views") == ["velho", "medio", "novo"]
    assert listed(order="views", published_within_days=180) == ["medio", "novo"]
    assert listed(order="recent", published_within_days=180) == ["novo", "medio"]
    assert admin.get(VIDEOS, params={"order": "inventada"}).status_code == 422

    exported = admin.get(
        f"{VIDEOS}/export.csv",
        params={"source_id": source_id, "order": "views", "published_within_days": 180},
    )
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/csv")
    rows = exported.content.decode("utf-8-sig").splitlines()
    assert rows[0].startswith("título,")
    assert [row.split(",")[-1] for row in rows[1:]] == [
        "https://www.youtube.com/watch?v=medio",
        "https://www.youtube.com/watch?v=novo",
    ]


# Portão de permissão


@pytest.mark.parametrize(
    "permission",
    [
        {},
        {"license_type": "CC_BY_ND"},
        {"license_type": "CC_BY_NC"},
        {"license_type": "CC_BY_SA"},
    ],
)
def test_blocked_source_never_reaches_the_api(admin: TestClient, permission: dict) -> None:
    source_id = new_source(admin, **permission)
    catalog = FakeCatalog([["a"]])
    result = run_discovery(source_id, catalog)
    assert result.denied_reason is not None
    assert catalog.list_calls == 0
    assert catalog.fetched == []
    assert videos_of(source_id) == []


def test_expired_authorization_never_reaches_the_api(admin: TestClient) -> None:
    now = datetime.now(UTC)
    source_id = new_source(
        admin,
        license_type="CC_BY",
        valid_from=(now - timedelta(days=2)).isoformat(),
        valid_until=(now - timedelta(days=1)).isoformat(),
    )
    catalog = FakeCatalog([["a"]])
    assert run_discovery(source_id, catalog).denied_reason == "EXPIRED"
    assert catalog.list_calls == 0


def test_archived_source_never_reaches_the_api(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    admin.delete(f"{SOURCES}/{source_id}")
    catalog = FakeCatalog([["a"]])
    assert run_discovery(source_id, catalog).denied_reason == "SOURCE_ARCHIVED"
    assert catalog.list_calls == 0


def test_non_youtube_source_is_not_polled(admin: TestClient) -> None:
    source_id = new_source(
        admin,
        url=f"https://archive.org/details/{uuid.uuid4().hex}",
        license_type="PUBLIC_DOMAIN",
    )
    catalog = FakeCatalog([["a"]])
    assert run_discovery(source_id, catalog).denied_reason == "PLATFORM_NOT_SUPPORTED"
    assert catalog.list_calls == 0


def test_changing_the_url_revokes_the_authorization(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    response = admin.put(
        f"{SOURCES}/{source_id}",
        json={
            "name": "Canal",
            "url": f"https://www.youtube.com/@outro{uuid.uuid4().hex[:12]}",
            "category": "RELIGION",
        },
    )
    assert response.json()["decision"]["allowed"] is False
    assert response.json()["decision"]["effective_status"] == "PENDING"
    catalog = FakeCatalog([["a"]])
    assert run_discovery(source_id, catalog).denied_reason is not None
    assert catalog.list_calls == 0


def test_editing_other_fields_keeps_the_authorization(admin: TestClient) -> None:
    url = f"https://www.youtube.com/@canal{uuid.uuid4().hex[:12]}"
    source_id = new_source(admin, url=url, license_type="CC_BY")
    response = admin.put(
        f"{SOURCES}/{source_id}", json={"name": "Novo", "url": url, "category": "MYSTERIES"}
    )
    assert response.json()["decision"]["allowed"] is True


def test_revocation_during_the_run_stops_further_pages(admin: TestClient) -> None:
    source_id = authorized_source(admin)

    class RevokingCatalog(FakeCatalog):
        def get_videos(self, video_ids: list[str]) -> list[VideoFacts]:
            revoked = admin.post(
                f"{SOURCES}/{source_id}/permissions",
                json={"status": "REJECTED", "license_type": "CC_BY"},
            )
            assert revoked.status_code == 201
            return super().get_videos(video_ids)

    catalog = RevokingCatalog([["a"], ["b"]])
    result = run_discovery(source_id, catalog)
    assert result.denied_reason == "STATUS_NOT_AUTHORIZED"
    assert "b" not in catalog.fetched
    assert [video.source_video_id for video in videos_of(source_id)] == ["a"]


# Descoberta, estados e licença do vídeo


def test_authorized_video_waits_for_a_file(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    result = run_discovery(source_id, FakeCatalog([["a"]]))
    assert result.inserted == 1
    video = videos_of(source_id)[0]
    assert video.processing_status == "AWAITING_ASSET"
    assert video.permission_status == "AUTHORIZED"
    assert video.license_type == "CC_BY"
    assert video.permission_reference == REFERENCE
    assert video.permission_id is not None
    assert video.source_url == "https://www.youtube.com/watch?v=a"
    assert video.source_channel == "Canal"
    assert video.duration_seconds == 1800
    assert video.relevance_score is not None
    assert video.relevance_breakdown is not None


def test_video_without_cc_label_is_rejected_under_a_cc_source(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    catalog = FakeCatalog([["a"]], {"a": facts("a", platform_license=PlatformLicense.STANDARD)})
    result = run_discovery(source_id, catalog)
    assert (result.inserted, result.rejected) == (1, 1)
    video = videos_of(source_id)[0]
    assert video.processing_status == "REJECTED"
    assert video.rejection_reason == "VIDEO_LICENSE_MISMATCH"
    assert video.license_type == "STANDARD_COPYRIGHT"


def test_standard_video_is_accepted_for_own_content(admin: TestClient) -> None:
    source_id = authorized_source(admin, "OWN_CONTENT")
    catalog = FakeCatalog([["a"]], {"a": facts("a", platform_license=PlatformLicense.STANDARD)})
    run_discovery(source_id, catalog)
    video = videos_of(source_id)[0]
    assert video.processing_status == "AWAITING_ASSET"
    assert video.license_type == "OWN_CONTENT"


def test_video_gate_follows_the_current_source_permission(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    run_discovery(source_id, FakeCatalog([["a"]]))
    video_id = videos_of(source_id)[0].id
    with get_session_factory()() as session:
        allowed = discovery.check_video_usage(session, video_id)
        assert allowed.allowed is True
        assert allowed.requires_attribution is True

    admin.post(
        f"{SOURCES}/{source_id}/permissions",
        json={"status": "REJECTED", "license_type": "CC_BY"},
    )
    with get_session_factory()() as session:
        assert discovery.check_video_usage(session, video_id).allowed is False
    # A revogação não reescreve o histórico de processamento (ADR-0005).
    assert videos_of(source_id)[0].processing_status == "AWAITING_ASSET"


def test_video_gate_denies_rejected_video_of_an_open_source(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    run_discovery(
        source_id,
        FakeCatalog([["a"]], {"a": facts("a", platform_license=PlatformLicense.STANDARD)}),
    )
    with get_session_factory()() as session:
        decision = discovery.check_video_usage(session, videos_of(source_id)[0].id)
    assert decision.allowed is False
    assert decision.reason is not None
    assert decision.reason.value == "VIDEO_LICENSE_MISMATCH"


def test_live_broadcast_waits_for_the_next_run(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    live = FakeCatalog([["a"]], {"a": facts("a", is_live=True, duration_seconds=0)})
    assert run_discovery(source_id, live).skipped_live == 1
    assert videos_of(source_id) == []
    assert run_discovery(source_id, FakeCatalog([["a"]])).inserted == 1


def test_video_missing_from_the_api_is_not_stored(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    result = run_discovery(source_id, FakeCatalog([["a", "b"]], {"a": facts("a")}))
    assert (result.inserted, result.unavailable) == (1, 1)


# Deduplicação


def test_second_run_does_not_duplicate(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    run_discovery(source_id, FakeCatalog([["a", "b"]]))
    catalog = FakeCatalog([["a", "b"]])
    result = run_discovery(source_id, catalog)
    assert (result.inserted, result.already_known) == (0, 2)
    assert catalog.fetched == []
    assert len(videos_of(source_id)) == 2


def test_only_new_videos_are_fetched_and_older_pages_are_skipped(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    run_discovery(source_id, FakeCatalog([["b"]]))
    catalog = FakeCatalog([["a", "b"], ["c"]])
    result = run_discovery(source_id, catalog)
    assert catalog.fetched == ["a"]
    assert catalog.pages_served == 1
    assert result.inserted == 1


def test_concurrent_insert_is_absorbed_by_the_unique_index(admin: TestClient) -> None:
    """Outra execução grava o mesmo vídeo entre a consulta e a inserção."""
    source_id = authorized_source(admin)

    class RacingCatalog(FakeCatalog):
        def get_videos(self, video_ids: list[str]) -> list[VideoFacts]:
            found = super().get_videos(video_ids)
            run_discovery(source_id, FakeCatalog([["a"]]))
            return found

    result = run_discovery(source_id, RacingCatalog([["a"]]))
    assert (result.inserted, result.already_known) == (0, 1)
    assert len(videos_of(source_id)) == 1


def test_database_refuses_duplicates_directly(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    run_discovery(source_id, FakeCatalog([["a"]]))
    video = videos_of(source_id)[0]
    with get_session_factory()() as session:
        session.add(
            SourceVideo(
                source_id=video.source_id,
                source_video_id=video.source_video_id,
                source_url=video.source_url,
                permission_status="AUTHORIZED",
                license_type="CC_BY",
                processing_status="AWAITING_ASSET",
                metadata_refreshed_at=NOW,
            )
        )
        with pytest.raises(IntegrityError, match="uq_source_videos"):
            session.flush()
        session.rollback()


def test_poll_respects_the_video_limit(admin: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISCOVERY_MAX_VIDEOS_PER_POLL", "3")
    get_settings.cache_clear()
    try:
        source_id = authorized_source(admin)
        catalog = FakeCatalog([["a", "b"], ["c", "d"], ["e"]])
        result = run_discovery(source_id, catalog)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
    assert result.inserted == 3
    assert catalog.pages_served == 2


def test_progress_survives_a_failure_on_a_later_page(admin: TestClient) -> None:
    source_id = authorized_source(admin)

    class FailingCatalog(FakeCatalog):
        def iter_video_id_pages(self, source_url: str) -> Iterator[list[str]]:
            yield ["a"]
            raise CatalogTransientError("caiu")

    with pytest.raises(CatalogTransientError):
        run_discovery(source_id, FailingCatalog([], {"a": facts("a")}))
    assert len(videos_of(source_id)) == 1


# Atualização e retenção de 30 dias


def set_age(source_id: str, days: float, now: datetime = NOW) -> None:
    with get_session_factory()() as session, session.begin():
        session.execute(
            update(SourceVideo)
            .where(SourceVideo.source_id == uuid.UUID(source_id))
            .values(metadata_refreshed_at=now - timedelta(days=days))
        )


def clear_other_videos(source_id: str) -> None:
    """Módulo compartilhado: expurgos e atualizações são globais."""
    with get_session_factory()() as session, session.begin():
        session.execute(
            update(SourceVideo)
            .where(SourceVideo.source_id != uuid.UUID(source_id))
            .values(metadata_refreshed_at=NOW + timedelta(days=365))
        )


def refresh(catalog: FakeCatalog | None, *, now: datetime = NOW) -> discovery.RefreshResult:
    with get_session_factory()() as session:
        return discovery.refresh_metadata(session, catalog, now=now)


def discovered(admin: TestClient, license_type: str = "CC_BY") -> str:
    source_id = authorized_source(admin, license_type)
    run_discovery(source_id, FakeCatalog([["a"]]))
    clear_other_videos(source_id)
    return source_id


def test_recent_metadata_is_left_alone(admin: TestClient) -> None:
    source_id = discovered(admin)
    set_age(source_id, 24)
    catalog = FakeCatalog([], {"a": facts("a", title="Novo")})
    assert refresh(catalog).refreshed == 0
    assert catalog.fetched == []


def test_metadata_is_refreshed_before_the_limit(admin: TestClient) -> None:
    source_id = discovered(admin)
    set_age(source_id, 26)
    assert refresh(FakeCatalog([], {"a": facts("a", title="Título novo")})).refreshed == 1
    video = videos_of(source_id)[0]
    assert video.title == "Título novo"
    assert video.metadata_refreshed_at == NOW


def test_expired_metadata_is_purged_without_the_api(admin: TestClient) -> None:
    source_id = discovered(admin)
    set_age(source_id, 30)
    assert refresh(None).purged == 1
    video = videos_of(source_id)[0]
    assert video.title is None
    assert video.description is None
    assert video.source_channel is None
    assert video.duration_seconds is None
    assert video.relevance_score is None
    assert video.relevance_breakdown is None
    assert video.platform_license is None
    assert video.metadata_purged_at is not None
    # O rastro de origem continua.
    assert video.source_video_id == "a"
    assert video.source_url == "https://www.youtube.com/watch?v=a"
    assert video.permission_id is not None


def test_purged_public_license_video_is_blocked_until_refreshed(admin: TestClient) -> None:
    source_id = discovered(admin)
    set_age(source_id, 31)
    refresh(None)
    video_id = videos_of(source_id)[0].id
    with get_session_factory()() as session:
        assert discovery.check_video_usage(session, video_id).allowed is False

    refresh(FakeCatalog([], {"a": facts("a")}))
    video = videos_of(source_id)[0]
    assert video.title is not None
    assert video.metadata_purged_at is None
    with get_session_factory()() as session:
        # A atualização usa a data real, e o vídeo volta a valer.
        assert discovery.check_video_usage(session, video_id).allowed is True


def test_video_removed_from_the_platform_is_purged_and_not_retried(admin: TestClient) -> None:
    source_id = discovered(admin)
    set_age(source_id, 26)
    assert refresh(FakeCatalog([], {})).unavailable == 1
    video = videos_of(source_id)[0]
    assert video.title is None
    assert video.unavailable_at is not None

    catalog = FakeCatalog([], {"a": facts("a")})
    set_age(source_id, 26)
    refresh(catalog)
    assert catalog.fetched == []


def test_refresh_rejects_a_video_that_lost_its_license(admin: TestClient) -> None:
    source_id = discovered(admin)
    set_age(source_id, 26)
    result = refresh(FakeCatalog([], {"a": facts("a", platform_license=PlatformLicense.STANDARD)}))
    assert result.rejected == 1
    video = videos_of(source_id)[0]
    assert video.processing_status == "REJECTED"
    assert video.rejection_reason == "VIDEO_LICENSE_MISMATCH"


def test_refresh_reinstates_a_video_that_gained_the_license(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    run_discovery(
        source_id,
        FakeCatalog([["a"]], {"a": facts("a", platform_license=PlatformLicense.STANDARD)}),
    )
    clear_other_videos(source_id)
    set_age(source_id, 26)
    assert refresh(FakeCatalog([], {"a": facts("a")})).reinstated == 1
    video = videos_of(source_id)[0]
    assert video.processing_status == "AWAITING_ASSET"
    assert video.rejection_reason is None
    assert video.license_type == "CC_BY"


def test_refresh_does_not_release_a_video_of_a_blocked_source(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    run_discovery(
        source_id,
        FakeCatalog([["a"]], {"a": facts("a", platform_license=PlatformLicense.STANDARD)}),
    )
    clear_other_videos(source_id)
    admin.post(
        f"{SOURCES}/{source_id}/permissions",
        json={"status": "REJECTED", "license_type": "CC_BY"},
    )
    set_age(source_id, 26)
    assert refresh(FakeCatalog([], {"a": facts("a")})).reinstated == 0
    assert videos_of(source_id)[0].processing_status == "REJECTED"


# Radar de audiência


MATURE = NOW - timedelta(days=30)


def audience_catalog(channel: str, views: dict[str, int], **overrides: Any) -> FakeCatalog:
    """Vídeos maduros de um canal só deste teste, para a mediana não misturar testes."""
    return FakeCatalog(
        [list(views)],
        {
            video_id: facts(
                video_id,
                channel_id=channel,
                view_count=count,
                published_at=MATURE,
                **overrides,
            )
            for video_id, count in views.items()
        },
    )


def by_id(source_id: str) -> dict[str, SourceVideo]:
    return {video.source_video_id: video for video in videos_of(source_id)}


BASE_VIEWS = {"v1": 100, "v2": 100, "v3": 100, "v4": 100, "v5": 100}


@pytest.mark.usefixtures("full_episodes_only")
def test_shorts_do_not_lower_the_channel_median(admin: TestClient) -> None:
    channel = f"UC{uuid.uuid4().hex}"
    source_id = authorized_source(admin)
    episodes = {**BASE_VIEWS, "alto": 300}
    shorts = {f"s{n}": 5 for n in range(10)}
    catalog = audience_catalog(channel, episodes)
    for video_id, count in shorts.items():
        catalog.videos[video_id] = facts(
            video_id,
            channel_id=channel,
            view_count=count,
            published_at=MATURE,
            title=f"Trecho {video_id} #shorts",
            duration_seconds=90,
        )
    catalog.pages[0].extend(shorts)
    run_discovery(source_id, catalog)

    videos = by_id(source_id)
    # A mediana vem só dos episódios completos (100), não dos Shorts (5).
    assert videos["alto"].outlier_ratio == pytest.approx(3.0)
    assert all(videos[video_id].outlier_ratio is None for video_id in shorts)


def test_outlier_is_measured_against_its_own_channel(admin: TestClient) -> None:
    channel = f"UC{uuid.uuid4().hex}"
    source_id = authorized_source(admin)
    catalog = audience_catalog(channel, {**BASE_VIEWS, "viral": 1000})
    catalog.pages[0].append("novo")
    catalog.videos["novo"] = facts("novo", channel_id=channel, view_count=5000)
    run_discovery(source_id, catalog)

    videos = by_id(source_id)
    assert videos["viral"].view_count == 1000
    assert videos["viral"].outlier_ratio == 10.0
    assert videos["viral"].relevance_breakdown is not None
    assert videos["viral"].relevance_breakdown["demand"] == 100
    assert videos["v1"].outlier_ratio == 1.0
    assert videos["viral"].relevance_score > videos["v1"].relevance_score
    # Publicado ontem: as views ainda não são comparáveis.
    assert videos["novo"].outlier_ratio is None
    assert videos["novo"].relevance_breakdown is not None
    assert videos["novo"].relevance_breakdown["demand"] is None


def test_channel_baseline_is_shared_between_sources(admin: TestClient) -> None:
    channel = f"UC{uuid.uuid4().hex}"
    run_discovery(authorized_source(admin), audience_catalog(channel, BASE_VIEWS))
    single = authorized_source(admin)
    run_discovery(single, audience_catalog(channel, {"avulso": 300}))
    assert by_id(single)["avulso"].outlier_ratio == 3.0


def test_small_channel_gets_no_demand(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    run_discovery(source_id, audience_catalog(f"UC{uuid.uuid4().hex}", {"a1": 100, "a2": 900}))
    assert {video.outlier_ratio for video in videos_of(source_id)} == {None}


def test_refresh_updates_views_and_ratio(admin: TestClient) -> None:
    channel = f"UC{uuid.uuid4().hex}"
    source_id = authorized_source(admin)
    run_discovery(source_id, audience_catalog(channel, {**BASE_VIEWS, "subiu": 100}))
    assert by_id(source_id)["subiu"].outlier_ratio == 1.0
    clear_other_videos(source_id)
    set_age(source_id, 26)

    views = {**BASE_VIEWS, "subiu": 2000}
    refresh(audience_catalog(channel, views))
    video = by_id(source_id)["subiu"]
    assert video.view_count == 2000
    assert video.outlier_ratio == 20.0
    assert video.relevance_breakdown is not None
    assert video.relevance_breakdown["demand"] == 100


def test_purge_removes_views_and_ratio(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    run_discovery(source_id, audience_catalog(f"UC{uuid.uuid4().hex}", BASE_VIEWS))
    assert all(video.outlier_ratio == 1.0 for video in videos_of(source_id))
    clear_other_videos(source_id)
    set_age(source_id, 30)
    refresh(None)
    for video in videos_of(source_id):
        assert video.view_count is None
        assert video.outlier_ratio is None


def test_video_list_exposes_audience(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    run_discovery(source_id, audience_catalog(f"UC{uuid.uuid4().hex}", BASE_VIEWS))
    item = admin.get(VIDEOS, params={"source_id": source_id}).json()["items"][0]
    assert item["view_count"] == 100
    assert item["outlier_ratio"] == 1.0


# Cota


def test_budget_is_enforced_atomically_per_day() -> None:
    day = datetime(2031, 1, 15, 20, tzinfo=UTC)
    with get_session_factory()() as session, session.begin():
        assert quota.reserve_units(session, units=2, budget=3, now=day) is True
        assert quota.reserve_units(session, units=1, budget=3, now=day) is True
        assert quota.reserve_units(session, units=1, budget=3, now=day) is False
        # Outro dia do Pacífico, cota nova.
        next_day = day + timedelta(days=1)
        assert quota.reserve_units(session, units=1, budget=3, now=next_day) is True


def test_exhausted_mark_blocks_until_the_next_day() -> None:
    day = datetime(2031, 2, 15, 20, tzinfo=UTC)
    with get_session_factory()() as session, session.begin():
        assert quota.reserve_units(session, units=1, budget=100, now=day) is True
        quota.mark_exhausted(session, now=day)
        assert quota.reserve_units(session, units=1, budget=100, now=day) is False
        status = quota.quota_status(session, now=day)
        assert status.exhausted is True
        assert status.units == 1
        assert quota.quota_status(session, now=day + timedelta(days=1)).exhausted is False


def test_guard_counts_even_when_the_outer_work_rolls_back() -> None:
    guard = quota.DbQuotaGuard()
    with get_session_factory()() as session:
        before = quota.quota_status(session, now=datetime.now(UTC)).units
        guard.reserve(1)
        session.rollback()
    with get_session_factory()() as session:
        assert quota.quota_status(session, now=datetime.now(UTC)).units == before + 1


def clear_today_quota(now: datetime) -> None:
    with get_session_factory()() as session, session.begin():
        row = session.get(ApiQuotaUsage, (quota.YOUTUBE_PROVIDER, quota.youtube_quota_day(now)))
        if row is not None:
            session.delete(row)


# Agendamento


def dispatch(*, key: bool = True, now: datetime = NOW) -> list[ProcessingJob]:
    with get_session_factory()() as session:
        created = discovery.dispatch_due_jobs(session, youtube_key_configured=key, now=now)
        session.commit()
        for job in created:
            session.expunge(job)
    return created


def job_source_ids(created: list[ProcessingJob]) -> list[str | None]:
    return [job.entity_id for job in created if job.job_type == discovery.DISCOVER_SOURCE_JOB]


def test_due_source_gets_one_job_per_interval(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    assert source_id in job_source_ids(dispatch())
    # Job ainda ativo: outro ciclo não cria um segundo.
    assert source_id not in job_source_ids(dispatch())


def test_blocked_source_gets_no_job(admin: TestClient) -> None:
    source_id = new_source(admin)
    assert source_id not in job_source_ids(dispatch())


def test_without_key_no_discovery_job_is_created(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    assert source_id not in job_source_ids(dispatch(key=False))


def test_exhausted_quota_pauses_discovery(admin: TestClient) -> None:
    now = datetime(2031, 3, 10, 20, tzinfo=UTC)
    source_id = authorized_source(admin)
    with get_session_factory()() as session, session.begin():
        quota.mark_exhausted(session, now=now)
    assert source_id not in job_source_ids(dispatch(now=now))


def test_recently_polled_source_is_not_due(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    now = datetime.now(UTC)
    with get_session_factory()() as session:
        discovery.discover_source(session, uuid.UUID(source_id), FakeCatalog([]), now=now)
    assert source_id not in job_source_ids(dispatch(now=now + timedelta(minutes=10)))
    assert source_id in job_source_ids(dispatch(now=now + timedelta(minutes=361)))


def test_refresh_job_is_created_once_per_hour(admin: TestClient) -> None:
    now = datetime(2032, 1, 1, 10, tzinfo=UTC)
    source_id = discovered(admin)
    set_age(source_id, 26, now=now)

    def refresh_jobs(moment: datetime) -> int:
        created = dispatch(now=moment)
        return sum(job.job_type == discovery.REFRESH_METADATA_JOB for job in created)

    assert refresh_jobs(now) == 1
    assert refresh_jobs(now + timedelta(minutes=5)) == 0
    assert refresh_jobs(now + timedelta(hours=1)) == 1


def test_expired_metadata_is_purged_even_without_key(admin: TestClient) -> None:
    now = datetime(2033, 1, 1, 10, tzinfo=UTC)
    source_id = discovered(admin)
    set_age(source_id, 31, now=now)
    created = dispatch(key=False, now=now)
    assert any(job.job_type == discovery.REFRESH_METADATA_JOB for job in created)


# Ciclo de vida do job


def queued_job(max_attempts: int = 3, timeout_seconds: int = 60) -> ProcessingJob:
    with get_session_factory()() as session:
        job = jobs.create_job(
            session,
            job_type="teste.job",
            queue="default",
            idempotency_key=f"teste:{uuid.uuid4()}",
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
        )
        assert job is not None
        session.commit()
        session.refresh(job)
        session.expunge(job)
        return job


def load_job(job_id: uuid.UUID) -> ProcessingJob:
    with get_session_factory()() as session:
        job = session.get(ProcessingJob, job_id)
        assert job is not None
        session.expunge(job)
        return job


class FakeTask:
    def __init__(self) -> None:
        self.request = SimpleNamespace(id=str(uuid.uuid4()))
        self.countdowns: list[float] = []

    def retry(self, *, countdown: float, max_retries: int | None) -> Retry:
        self.countdowns.append(countdown)
        assert max_retries is None
        return Retry()


def test_idempotency_key_blocks_a_second_job() -> None:
    key = f"teste:{uuid.uuid4()}"
    with get_session_factory()() as session:
        arguments: dict[str, Any] = {
            "job_type": "teste.job",
            "queue": "default",
            "idempotency_key": key,
            "timeout_seconds": 60,
            "max_attempts": 1,
        }
        assert jobs.create_job(session, **arguments) is not None
        assert jobs.create_job(session, **arguments) is None
        session.rollback()


def test_success_records_result_duration_and_log() -> None:
    job = queued_job()
    run_job(FakeTask(), str(job.id), lambda *_: WorkResult({"inserted": 2}))
    done = load_job(job.id)
    assert done.status == JobStatus.SUCCEEDED.value
    assert done.result == {"inserted": 2}
    assert done.attempt == 1
    assert done.duration_ms is not None
    assert done.finished_at is not None
    with get_session_factory()() as session:
        assert jobs.list_job_logs(session, job.id)[0].message == "Concluído."


def test_redelivered_message_does_not_run_twice() -> None:
    job = queued_job()
    calls: list[int] = []

    def work(*_: Any) -> WorkResult:
        calls.append(1)
        return WorkResult({})

    run_job(FakeTask(), str(job.id), work)
    run_job(FakeTask(), str(job.id), work)
    assert len(calls) == 1
    assert load_job(job.id).attempt == 1


def test_message_for_unknown_job_is_ignored() -> None:
    run_job(FakeTask(), str(uuid.uuid4()), lambda *_: pytest.fail("não deveria executar"))


@pytest.mark.parametrize("error", [CatalogTransientError("caiu"), SoftTimeLimitExceeded()])
def test_transient_error_retries_and_then_runs_again(error: Exception) -> None:
    job = queued_job()
    task = FakeTask()

    def fail(*_: Any) -> WorkResult:
        raise error

    with pytest.raises(Retry):
        run_job(task, str(job.id), fail)
    waiting = load_job(job.id)
    assert waiting.status == JobStatus.RETRYING.value
    assert waiting.error_message
    assert task.countdowns

    run_job(FakeTask(), str(job.id), lambda *_: WorkResult({"ok": True}))
    done = load_job(job.id)
    assert done.status == JobStatus.SUCCEEDED.value
    assert done.attempt == 2
    assert done.error_message is None


def test_attempts_are_limited() -> None:
    job = queued_job(max_attempts=2)

    def fail(*_: Any) -> WorkResult:
        raise CatalogTransientError("caiu")

    with pytest.raises(Retry):
        run_job(FakeTask(), str(job.id), fail)
    run_job(FakeTask(), str(job.id), fail)
    done = load_job(job.id)
    assert done.status == JobStatus.FAILED.value
    assert done.attempt == 2


@pytest.mark.parametrize(
    "error", [CatalogPermanentError("não dá"), QuotaExhaustedError("sem cota")]
)
def test_permanent_error_does_not_retry(error: Exception) -> None:
    job = queued_job()

    def fail(*_: Any) -> WorkResult:
        raise error

    run_job(FakeTask(), str(job.id), fail)
    done = load_job(job.id)
    assert done.status == JobStatus.FAILED.value
    assert done.attempt == 1
    assert done.error_type == type(error).__name__


def test_unexpected_error_hides_details_from_the_panel() -> None:
    job = queued_job()

    def fail(*_: Any) -> WorkResult:
        raise RuntimeError("postgresql://usuario:senha@host")

    run_job(FakeTask(), str(job.id), fail)
    done = load_job(job.id)
    assert done.status == JobStatus.FAILED.value
    assert done.error_type == "INTERNAL_ERROR"
    assert done.error_message is not None
    assert "senha" not in done.error_message
    with get_session_factory()() as session:
        logs = list(session.scalars(select(ProcessingLog).where(ProcessingLog.job_id == job.id)))
    assert all("senha" not in log.message for log in logs)


def test_failed_work_rolls_back_partial_writes() -> None:
    job = queued_job()
    source_marker = f"parcial-{uuid.uuid4()}"

    def fail(session: Any, _: ProcessingJob) -> WorkResult:
        jobs.create_job(
            session,
            job_type=source_marker,
            queue="default",
            idempotency_key=source_marker,
            timeout_seconds=60,
            max_attempts=1,
        )
        raise CatalogPermanentError("não dá")

    run_job(FakeTask(), str(job.id), fail)
    with get_session_factory()() as session:
        count = session.scalar(
            select(func.count())
            .select_from(ProcessingJob)
            .where(ProcessingJob.job_type == source_marker)
        )
    assert count == 0


def test_job_that_stops_reporting_progress_is_closed_early() -> None:
    stalled = queued_job(timeout_seconds=4 * 3600)
    with get_session_factory()() as session:
        assert jobs.claim_job(session, stalled.id, "tarefa") is not None
        session.commit()
    jobs.ProgressReporter(stalled.id)(0.3)
    now = datetime.now(UTC)
    with get_session_factory()() as session:
        jobs.reap_stale_jobs(session, now=now + timedelta(minutes=10))
        session.commit()
    assert load_job(stalled.id).status == JobStatus.RUNNING.value
    with get_session_factory()() as session:
        jobs.reap_stale_jobs(session, now=now + timedelta(minutes=21))
        session.commit()
    job = load_job(stalled.id)
    assert job.error_type == "STALE"
    assert "parou de avançar" in (job.error_message or "")


def test_stale_jobs_are_closed_and_recent_ones_are_kept() -> None:
    running = queued_job()
    waiting = queued_job()
    with get_session_factory()() as session:
        claimed = jobs.claim_job(session, running.id, "tarefa")
        assert claimed is not None
        session.commit()
    now = datetime.now(UTC)

    with get_session_factory()() as session:
        jobs.reap_stale_jobs(session, now=now)
        session.commit()
    assert load_job(running.id).status == JobStatus.RUNNING.value
    assert load_job(waiting.id).status == JobStatus.QUEUED.value

    with get_session_factory()() as session:
        jobs.reap_stale_jobs(session, now=now + timedelta(minutes=5))
        session.commit()
    assert load_job(running.id).error_type == "STALE"
    assert load_job(waiting.id).status == JobStatus.QUEUED.value

    with get_session_factory()() as session:
        jobs.reap_stale_jobs(session, now=now + timedelta(hours=2))
        session.commit()
    assert load_job(waiting.id).status == JobStatus.FAILED.value


def test_retry_delay_module_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "retry_delay", lambda _: 7.0)
    job = queued_job()
    task = FakeTask()

    def fail(*_: Any) -> WorkResult:
        raise CatalogTransientError("caiu")

    with pytest.raises(Retry):
        run_job(task, str(job.id), fail)
    assert task.countdowns == [7.0]


# Tarefas


def job_for_source(source_id: str) -> ProcessingJob:
    with get_session_factory()() as session:
        job = jobs.create_job(
            session,
            job_type=discovery.DISCOVER_SOURCE_JOB,
            queue="default",
            idempotency_key=f"teste:{uuid.uuid4()}",
            timeout_seconds=60,
            max_attempts=1,
            entity_type="source",
            entity_id=source_id,
        )
        assert job is not None
        session.commit()
        session.refresh(job)
        session.expunge(job)
        return job


def test_task_without_key_fails_with_clear_message(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(discovery_tasks, "youtube_key", lambda: None)
    job = job_for_source(authorized_source(admin))
    run_job(FakeTask(), str(job.id), discovery_tasks.discover_work)
    done = load_job(job.id)
    assert done.status == JobStatus.FAILED.value
    assert "YOUTUBE_API_KEY" in (done.error_message or "")


def test_task_for_blocked_source_is_skipped_without_opening_the_api(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    catalog = FakeCatalog([["a"]])

    class Context:
        def __enter__(self) -> FakeCatalog:
            return catalog

        def __exit__(self, *_: object) -> None:
            return None

    monkeypatch.setattr(discovery_tasks, "open_catalog", Context)
    source_id = new_source(admin)
    job = job_for_source(source_id)
    run_job(FakeTask(), str(job.id), discovery_tasks.discover_work)
    done = load_job(job.id)
    assert done.status == JobStatus.SKIPPED.value
    assert done.error_type == "STATUS_NOT_AUTHORIZED"
    assert catalog.list_calls == 0


# API


def test_discover_now_enqueues_and_audits(admin: TestClient, enqueued: list[ProcessingJob]) -> None:
    source_id = authorized_source(admin)
    response = admin.post(f"{SOURCES}/{source_id}/discover")
    assert response.status_code == 202, response.text
    assert [str(job.id) for job in enqueued] == [response.json()["job_id"]]
    events = admin.get("/api/v1/audit", params={"entity_id": source_id, "limit": 20}).json()
    assert "source.discovery_requested" in [item["action"] for item in events["items"]]


def test_discover_now_refuses_a_second_active_job(
    admin: TestClient, enqueued: list[ProcessingJob]
) -> None:
    source_id = authorized_source(admin)
    assert admin.post(f"{SOURCES}/{source_id}/discover").status_code == 202
    assert admin.post(f"{SOURCES}/{source_id}/discover").status_code == 409
    assert len(enqueued) == 1


def test_discover_now_is_blocked_by_the_gate(
    admin: TestClient, enqueued: list[ProcessingJob]
) -> None:
    source_id = new_source(admin)
    assert admin.post(f"{SOURCES}/{source_id}/discover").status_code == 409
    assert enqueued == []


def test_discover_now_refuses_other_platforms(
    admin: TestClient, enqueued: list[ProcessingJob]
) -> None:
    source_id = new_source(
        admin,
        url=f"https://archive.org/details/{uuid.uuid4().hex}",
        license_type="PUBLIC_DOMAIN",
    )
    assert admin.post(f"{SOURCES}/{source_id}/discover").status_code == 409
    assert enqueued == []


def test_broker_failure_marks_the_job_as_failed(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_: ProcessingJob) -> None:
        raise ConnectionError

    monkeypatch.setattr(jobs, "enqueue", fail)
    source_id = authorized_source(admin)
    assert admin.post(f"{SOURCES}/{source_id}/discover").status_code == 503
    listed = admin.get("/api/v1/jobs", params={"entity_id": source_id}).json()
    assert listed["items"][0]["status"] == "FAILED"
    assert listed["items"][0]["error_type"] == "ENQUEUE_FAILED"


def test_reviewer_reads_but_cannot_trigger(
    admin: TestClient, login: Callable[..., TestClient], enqueued: list[ProcessingJob]
) -> None:
    source_id = authorized_source(admin)
    reviewer = login(UserRole.REVIEWER)
    assert reviewer.post(f"{SOURCES}/{source_id}/discover").status_code == 403
    assert enqueued == []
    assert reviewer.get(VIDEOS).status_code == 200
    assert reviewer.get("/api/v1/jobs").status_code == 200
    assert reviewer.get("/api/v1/discovery/status").status_code == 200


def test_video_list_orders_by_score_and_filters(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    catalog = FakeCatalog(
        [["forte", "fraco", "recusado"]],
        {
            "forte": facts("forte", title="Debate sobre Deus e a Bíblia?"),
            "fraco": facts("fraco", title="Bastidores", duration_seconds=30),
            "recusado": facts("recusado", platform_license=PlatformLicense.STANDARD),
        },
    )
    run_discovery(source_id, catalog)
    body = admin.get(VIDEOS, params={"source_id": source_id}).json()
    assert body["total"] == 3
    awaiting = admin.get(VIDEOS, params={"source_id": source_id, "status": "AWAITING_ASSET"}).json()
    assert [item["source_video_id"] for item in awaiting["items"]] == ["forte", "fraco"]
    assert awaiting["items"][0]["relevance_score"] > awaiting["items"][1]["relevance_score"]
    assert awaiting["items"][0]["decision"]["allowed"] is True

    rejected = admin.get(VIDEOS, params={"source_id": source_id, "status": "REJECTED"}).json()
    assert rejected["items"][0]["decision"]["reason"] == "VIDEO_LICENSE_MISMATCH"
    assert rejected["items"][0]["decision"]["allowed"] is False

    found = admin.get(VIDEOS, params={"source_id": source_id, "q": "bastidores"}).json()
    assert [item["source_video_id"] for item in found["items"]] == ["fraco"]
    assert admin.get(VIDEOS, params={"source_id": source_id, "q": "%"}).json()["total"] == 0


def test_video_detail_and_unknown_ids(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    run_discovery(source_id, FakeCatalog([["a"]]))
    video_id = admin.get(VIDEOS, params={"source_id": source_id}).json()["items"][0]["id"]
    assert admin.get(f"{VIDEOS}/{video_id}").json()["source_video_id"] == "a"
    assert admin.get(f"{VIDEOS}/{uuid.uuid4()}").status_code == 404
    assert admin.get(f"/api/v1/jobs/{uuid.uuid4()}").status_code == 404
    assert admin.get(f"/api/v1/jobs/{uuid.uuid4()}/logs").status_code == 404


def test_job_endpoints_show_result_and_logs(admin: TestClient) -> None:
    source_id = authorized_source(admin)
    job = job_for_source(source_id)
    run_job(FakeTask(), str(job.id), lambda *_: WorkResult({"inserted": 1}))
    assert admin.get(f"/api/v1/jobs/{job.id}").json()["result"] == {"inserted": 1}
    assert admin.get(f"/api/v1/jobs/{job.id}/logs").json()[0]["level"] == "INFO"
    listed = admin.get("/api/v1/jobs", params={"status": "SUCCEEDED", "entity_id": source_id})
    assert [item["id"] for item in listed.json()["items"]] == [str(job.id)]


def test_status_reports_quota_and_counts(admin: TestClient) -> None:
    now = datetime.now(UTC)
    clear_today_quota(now)
    quota.DbQuotaGuard().reserve(1)
    source_id = authorized_source(admin)
    run_discovery(source_id, FakeCatalog([["a"]]))
    body = admin.get("/api/v1/discovery/status").json()
    assert body["quota"]["units"] == 1
    assert body["quota"]["budget"] == get_settings().youtube_quota_discovery_budget
    assert body["videos_by_status"]["AWAITING_ASSET"] >= 1
