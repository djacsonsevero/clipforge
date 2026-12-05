from collections.abc import Callable

import httpx2
import pytest

from clipforge_core.domain.catalog import (
    CatalogPermanentError,
    CatalogTransientError,
    QuotaExhaustedError,
)
from clipforge_core.domain.enums import PlatformLicense
from clipforge_youtube.client import YouTubeClient, parse_duration
from clipforge_youtube.urls import SourceTarget, TargetKind, parse_source_url

KEY = "chave-secreta-de-teste"
CHANNEL = "https://www.youtube.com/@canal"


class FakeQuota:
    def __init__(self, *, available: int = 1000) -> None:
        self.available = available
        self.spent = 0
        self.exhausted = False

    def reserve(self, units: int) -> None:
        if self.spent + units > self.available:
            raise QuotaExhaustedError("sem cota")
        self.spent += units

    def mark_exhausted(self) -> None:
        self.exhausted = True


Handler = Callable[[httpx2.Request], httpx2.Response]


def make_client(handler: Handler, quota: FakeQuota | None = None) -> YouTubeClient:
    return YouTubeClient(KEY, quota or FakeQuota(), transport=httpx2.MockTransport(handler))


def error_response(status: int, reason: str) -> httpx2.Response:
    return httpx2.Response(
        status, json={"error": {"message": f"detalhe {KEY}", "errors": [{"reason": reason}]}}
    )


def channel_api(pages: list[list[str]]) -> Handler:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/channels"):
            return httpx2.Response(
                200,
                json={"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU123"}}}]},
            )
        token = request.url.params.get("pageToken", "0")
        index = int(token)
        body: dict = {"items": [{"contentDetails": {"videoId": item}} for item in pages[index]]}
        if index + 1 < len(pages):
            body["nextPageToken"] = str(index + 1)
        return httpx2.Response(200, json=body)

    return handler


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.youtube.com/@canal", SourceTarget(TargetKind.HANDLE, "@canal")),
        ("https://www.youtube.com/@canal/videos", SourceTarget(TargetKind.HANDLE, "@canal")),
        ("https://m.youtube.com/@canal.pt", SourceTarget(TargetKind.HANDLE, "@canal.pt")),
        ("https://youtube.com/%40canal", SourceTarget(TargetKind.HANDLE, "@canal")),
        (
            "https://www.youtube.com/channel/UCabcdefghijklmnopqrstuv",
            SourceTarget(TargetKind.CHANNEL_ID, "UCabcdefghijklmnopqrstuv"),
        ),
        ("https://www.youtube.com/user/nome", SourceTarget(TargetKind.USERNAME, "nome")),
        (
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10",
            SourceTarget(TargetKind.VIDEO, "dQw4w9WgXcQ"),
        ),
        ("https://youtu.be/dQw4w9WgXcQ", SourceTarget(TargetKind.VIDEO, "dQw4w9WgXcQ")),
        (
            "https://www.youtube.com/shorts/dQw4w9WgXcQ",
            SourceTarget(TargetKind.VIDEO, "dQw4w9WgXcQ"),
        ),
    ],
)
def test_supported_urls(url: str, expected: SourceTarget) -> None:
    assert parse_source_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/",
        "https://www.youtube.com/playlist?list=PL123",
        "https://www.youtube.com/c/antigo",
        "https://www.youtube.com/channel/invalido",
        "https://www.youtube.com/watch?v=curto",
        "https://www.youtube.com/watch",
        "https://youtube.com.evil.example/@canal",
        "https://notyoutube.com/@canal",
        "https://example.com/@canal",
    ],
)
def test_unsupported_urls_are_refused(url: str) -> None:
    with pytest.raises(CatalogPermanentError):
        parse_source_url(url)


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("PT1H2M3S", 3723),
        ("PT45S", 45),
        ("PT10M", 600),
        ("P1DT1S", 86401),
        ("P0D", 0),
        ("invalido", None),
        (None, None),
    ],
)
def test_parse_duration(value: str | None, seconds: int | None) -> None:
    assert parse_duration(value) == seconds


def test_key_travels_in_header_and_never_in_url() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return channel_api([["a"]])(request)

    list(make_client(handler).iter_video_id_pages(CHANNEL))
    assert seen
    for request in seen:
        assert request.headers["x-goog-api-key"] == KEY
        assert KEY not in str(request.url)


def test_pagination_follows_tokens_and_counts_quota() -> None:
    quota = FakeQuota()
    client = make_client(channel_api([["a", "b"], ["c"]]), quota)
    assert list(client.iter_video_id_pages(CHANNEL)) == [["a", "b"], ["c"]]
    assert quota.spent == 3  # canal + 2 páginas


def test_stopping_early_does_not_fetch_more_pages() -> None:
    quota = FakeQuota()
    pages = make_client(channel_api([["a"], ["b"]]), quota).iter_video_id_pages(CHANNEL)
    assert next(pages) == ["a"]
    assert quota.spent == 2


def test_single_video_source_spends_no_quota_to_list() -> None:
    quota = FakeQuota()
    client = make_client(lambda _: pytest.fail("não deveria chamar a API"), quota)
    assert list(client.iter_video_id_pages("https://youtu.be/dQw4w9WgXcQ")) == [["dQw4w9WgXcQ"]]
    assert quota.spent == 0


def test_search_list_is_never_used() -> None:
    paths: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        paths.append(request.url.path)
        if request.url.path.endswith("/videos"):
            return httpx2.Response(200, json={"items": []})
        return channel_api([["a"]])(request)

    client = make_client(handler)
    list(client.iter_video_id_pages(CHANNEL))
    client.get_videos(["a"])
    assert paths
    assert not any("search" in path for path in paths)


def test_channel_without_uploads_returns_nothing() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/channels"):
            return channel_api([[]])(request)
        return error_response(404, "playlistNotFound")

    assert list(make_client(handler).iter_video_id_pages(CHANNEL)) == []


def test_unknown_channel_is_permanent() -> None:
    client = make_client(lambda _: httpx2.Response(200, json={"items": []}))
    with pytest.raises(CatalogPermanentError, match="Canal não encontrado"):
        list(client.iter_video_id_pages(CHANNEL))


def test_get_videos_maps_fields_and_splits_batches() -> None:
    requested: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        ids = request.url.params["id"].split(",")
        requested.append(len(ids))
        return httpx2.Response(
            200,
            json={
                "items": [
                    {
                        "id": item,
                        "snippet": {
                            "title": "Título",
                            "description": "Texto",
                            "tags": ["fé"],
                            "channelId": "UC1",
                            "channelTitle": "Canal",
                            "publishedAt": "2026-01-02T03:04:05Z",
                            "liveBroadcastContent": "none",
                        },
                        "contentDetails": {"duration": "PT10M", "licensedContent": False},
                        "status": {"license": "creativeCommon"},
                        "statistics": {"viewCount": "12345"},
                    }
                    for item in ids
                ]
            },
        )

    facts = make_client(handler).get_videos([f"id{index}" for index in range(120)])
    assert requested == [50, 50, 20]
    assert facts[0].view_count == 12345
    first = facts[0]
    assert first.url == "https://www.youtube.com/watch?v=id0"
    assert first.duration_seconds == 600
    assert first.platform_license is PlatformLicense.CREATIVE_COMMONS
    assert first.published_at is not None
    assert first.published_at.tzinfo is not None
    assert first.tags == ("fé",)
    assert first.is_live is False


@pytest.mark.parametrize(
    ("license_value", "expected"),
    [("youtube", PlatformLicense.STANDARD), ("novidade", None), (None, None)],
)
def test_unknown_license_stays_empty(
    license_value: str | None, expected: PlatformLicense | None
) -> None:
    status = {"license": license_value} if license_value else {}
    client = make_client(
        lambda _: httpx2.Response(200, json={"items": [{"id": "a", "status": status}]})
    )
    assert client.get_videos(["a"])[0].platform_license is expected


def test_upcoming_broadcast_is_flagged_as_live() -> None:
    client = make_client(
        lambda _: httpx2.Response(
            200, json={"items": [{"id": "a", "snippet": {"liveBroadcastContent": "upcoming"}}]}
        )
    )
    assert client.get_videos(["a"])[0].is_live is True


def test_provider_quota_error_stops_calls_for_the_day() -> None:
    quota = FakeQuota()
    client = make_client(lambda _: error_response(403, "quotaExceeded"), quota)
    with pytest.raises(QuotaExhaustedError):
        client.get_videos(["a"])
    assert quota.exhausted is True


def test_local_budget_blocks_the_call_before_it_is_made() -> None:
    client = make_client(lambda _: pytest.fail("não deveria chamar a API"), FakeQuota(available=0))
    with pytest.raises(QuotaExhaustedError):
        client.get_videos(["a"])


@pytest.mark.parametrize(
    "response",
    [
        error_response(403, "rateLimitExceeded"),
        error_response(429, "outro"),
        httpx2.Response(503, text="indisponível"),
        httpx2.Response(500, json={"error": "formato inesperado"}),
    ],
)
def test_temporary_failures_are_transient(response: httpx2.Response) -> None:
    with pytest.raises(CatalogTransientError):
        make_client(lambda _: response).get_videos(["a"])


def test_network_failure_is_transient() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("falhou", request=request)

    with pytest.raises(CatalogTransientError):
        make_client(handler).get_videos(["a"])


@pytest.mark.parametrize(
    ("status", "reason", "message"),
    [
        (400, "keyInvalid", "recusou a chave"),
        (403, "accessNotConfigured", "não está ativada"),
        (403, "desconhecido", "recusou a consulta"),
    ],
)
def test_permanent_errors_never_expose_the_provider_response(
    status: int, reason: str, message: str
) -> None:
    client = make_client(lambda _: error_response(status, reason))
    with pytest.raises(CatalogPermanentError, match=message) as caught:
        client.get_videos(["a"])
    assert KEY not in caught.value.message
    assert "detalhe" not in caught.value.message


def test_statistics_come_in_the_same_call() -> None:
    parts: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        parts.append(request.url.params["part"])
        return httpx2.Response(200, json={"items": [{"id": "a"}]})

    make_client(handler).get_videos(["a"])
    assert parts == ["snippet,contentDetails,status,statistics"]


@pytest.mark.parametrize("statistics", [{}, {"viewCount": None}, {"viewCount": "oculto"}])
def test_hidden_view_count_stays_empty(statistics: dict[str, object]) -> None:
    client = make_client(
        lambda _: httpx2.Response(200, json={"items": [{"id": "a", "statistics": statistics}]})
    )
    assert client.get_videos(["a"])[0].view_count is None
