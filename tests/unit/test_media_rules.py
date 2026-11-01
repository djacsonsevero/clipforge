from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest

from clipforge_core.domain.acquisition import (
    UrlNotAllowedError,
    check_direct_url,
    extension_of,
    is_public_address,
)
from clipforge_core.domain.catalog import (
    CatalogPermanentError,
    CatalogTransientError,
    MediaFileError,
)
from clipforge_core.domain.transcript import TranscriptSegmentData, average_confidence
from clipforge_storage import InvalidKeyError, LocalStorage, sha256_of
from clipforge_transcription.audio import extract_audio, probe
from clipforge_transcription.engine import convert_segment, load_wav_samples
from clipforge_worker import fetching


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=abc",
        "https://youtube.com/watch?v=abc",
        "https://youtu.be/abc",
        "https://m.youtube.com/watch?v=abc",
        "https://rr1---sn-abc.googlevideo.com/videoplayback",
        "https://www.youtube-nocookie.com/embed/abc",
        "ftp://example.com/a.mp4",
        "file:///etc/passwd",
        "https://usuario:senha@example.com/a.mp4",
        "nada",
    ],
)
def test_direct_url_refuses(url: str) -> None:
    with pytest.raises(UrlNotAllowedError):
        check_direct_url(url)


@pytest.mark.parametrize(
    "url", ["https://archive.org/download/x/a.mp3", "https://notyoutube.com/a.mp4"]
)
def test_direct_url_accepts(url: str) -> None:
    assert check_direct_url(url)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.18.0.5",
        "192.168.1.1",
        "169.254.169.254",
        "::1",
        "fd00::1",
        "::ffff:10.0.0.1",
        "0.0.0.0",  # noqa: S104
    ],
)
def test_internal_addresses_are_not_public(address: str) -> None:
    assert is_public_address(address) is False


@pytest.mark.parametrize("address", ["8.8.8.8", "2001:4860:4860::8888"])
def test_public_addresses(address: str) -> None:
    assert is_public_address(address) is True


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("Vídeo Final.MP4", "mp4"),
        ("a.b.mkv", "mkv"),
        ("audio.wav", "wav"),
        ("sem_extensao", None),
        ("script.sh", None),
        ("playlist.m3u8", None),
        ("video.mp4.exe", None),
    ],
)
def test_upload_extensions(filename: str, expected: str | None) -> None:
    assert extension_of(filename) == expected


@pytest.mark.parametrize(
    "key",
    ["../fora", "videos/../../fora", "/etc/passwd", "videos//a", "Videos/A", "videos/a b", ""],
)
def test_storage_refuses_unsafe_keys(tmp_path: Path, key: str) -> None:
    with pytest.raises(InvalidKeyError):
        LocalStorage(tmp_path).path_for(key)


def test_storage_stays_inside_root_and_deletes(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    path = storage.path_for("videos/abc/original-1.mp4")
    assert path.is_relative_to(tmp_path.resolve())
    path.write_bytes(b"x")
    assert sha256_of(path) == "2d711642b726b04401627ca9fbac32f5c8530fb1903cc4db02258717921a4881"
    storage.delete("videos/abc/original-1.mp4")
    assert not path.exists()
    storage.delete("videos/abc/original-1.mp4")


def word(start: float, end: float, text: str, probability: float = 0.9) -> SimpleNamespace:
    return SimpleNamespace(start=start, end=end, word=text, probability=probability)


def raw_segment(**overrides: object) -> SimpleNamespace:
    values: dict = {
        "start": 12.4,
        "end": 15.9,
        "text": " Existe uma coisa ",
        "avg_logprob": -0.2,
        "words": [word(12.4, 12.9, " Existe"), word(13.0, 13.2, " uma")],
    }
    return SimpleNamespace(**{**values, **overrides})


def test_segment_keeps_times_in_ms_and_exact_text() -> None:
    segment = convert_segment(raw_segment())
    assert segment is not None
    assert (segment.start_ms, segment.end_ms) == (12400, 15900)
    assert segment.text == "Existe uma coisa"
    assert segment.confidence == 0.9
    assert [item.text for item in segment.words] == ["Existe", "uma"]
    assert segment.words[0].start_ms == 12400


def test_confidence_differs_between_segments_of_the_same_window() -> None:
    sure = convert_segment(raw_segment(words=[word(1, 2, "a", 0.9)]))
    unsure = convert_segment(raw_segment(words=[word(3, 4, "b", 0.3)]))
    assert sure is not None
    assert unsure is not None
    assert sure.confidence > unsure.confidence


def test_segment_without_words_falls_back_to_the_window_confidence() -> None:
    segment = convert_segment(raw_segment(words=[]))
    assert segment is not None
    assert 0.8 < segment.confidence < 0.82


def test_empty_segment_is_dropped() -> None:
    assert convert_segment(raw_segment(text="   ")) is None


def test_zero_length_times_stay_valid_for_the_database() -> None:
    segment = convert_segment(raw_segment(start=5.0, end=5.0, words=[word(5.0, 5.0, "a")]))
    assert segment is not None
    assert segment.end_ms > segment.start_ms
    assert segment.words[0].end_ms > segment.words[0].start_ms


def test_average_confidence_weights_by_duration() -> None:
    long = TranscriptSegmentData(0, 9000, "a", 0.9, ())
    short = TranscriptSegmentData(9000, 10000, "b", 0.1, ())
    assert average_confidence((long, short)) == 0.82
    assert average_confidence(()) is None


def test_wav_samples_are_normalized_floats(tmp_path: Path) -> None:
    source = tmp_path / "a.mp3"
    generate(source, *SINE)
    target = tmp_path / "saida.wav"
    extract_audio(source, target, timeout_seconds=60)
    samples = load_wav_samples(target)
    assert samples.dtype.name == "float32"
    assert 1.9 * 16000 < len(samples) < 2.2 * 16000
    assert 0 < float(abs(samples).max()) <= 1


def generate(path: Path, *arguments: str) -> None:
    import subprocess

    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", *arguments, "-y", str(path)],
        check=True,
        timeout=60,
    )


SINE = ("-f", "lavfi", "-i", "sine=frequency=440:duration=2")
COLOR = ("-f", "lavfi", "-i", "color=size=320x240:duration=2")


def test_probe_reads_video_and_audio(tmp_path: Path) -> None:
    path = tmp_path / "video.mp4"
    generate(path, *COLOR, *SINE, "-shortest", "-c:v", "libx264", "-c:a", "aac")
    info = probe(path)
    assert (info.width, info.height) == (320, 240)
    assert info.codec == "h264"
    assert info.has_audio is True
    assert info.duration_seconds == 2


def test_probe_reports_video_without_audio(tmp_path: Path) -> None:
    path = tmp_path / "mudo.mp4"
    generate(path, *COLOR, "-c:v", "libx264")
    assert probe(path).has_audio is False


def test_extract_audio_produces_16khz_mono_wav(tmp_path: Path) -> None:
    source = tmp_path / "a.mp3"
    generate(source, *SINE)
    target = tmp_path / "saida.wav"
    extract_audio(source, target, timeout_seconds=60)
    info = probe(target)
    assert info.codec == "pcm_s16le"
    assert info.has_audio is True


def test_garbage_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "falso.mp4"
    path.write_bytes(b"isto nao e um video" * 100)
    with pytest.raises(MediaFileError):
        probe(path)


def test_playlist_disguised_as_video_cannot_read_other_files(tmp_path: Path) -> None:
    """Um HLS com extensão .mp4 tentaria ler o arquivo apontado, como um segredo do disco."""
    secret = tmp_path / "segredo.mp3"
    generate(secret, *SINE)
    disguised = tmp_path / "video.mp4"
    disguised.write_text(
        f"#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:0\n#EXTINF:2.0,\nfile://{secret}\n#EXT-X-ENDLIST\n"
    )
    with pytest.raises(MediaFileError):
        probe(disguised)
    target = tmp_path / "saida.wav"
    with pytest.raises(MediaFileError):
        extract_audio(disguised, target, timeout_seconds=30)
    assert not target.exists()


def fetch_with(
    handler: object,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    addresses: dict[str, list[str]] | None = None,
    url: str = "https://acervo.example/a.mp4",
    max_bytes: int = 1000,
) -> tuple[str, int]:
    known = addresses or {}
    monkeypatch.setattr(fetching, "_resolve", lambda host: known.get(host, ["8.8.8.8"]))
    return fetching.download(
        url,
        tmp_path / "saida.mp4",
        max_bytes=max_bytes,
        transport=httpx2.MockTransport(handler),  # type: ignore[arg-type]
    )


def test_download_returns_hash_and_size(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sha256, size = fetch_with(lambda _: httpx2.Response(200, content=b"x"), tmp_path, monkeypatch)
    assert size == 1
    assert sha256.startswith("2d711642")
    assert (tmp_path / "saida.mp4").read_bytes() == b"x"


def test_download_refuses_host_resolving_to_internal_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(_: httpx2.Request) -> httpx2.Response:
        pytest.fail("não deveria conectar")

    with pytest.raises(CatalogPermanentError, match="endereço público"):
        fetch_with(
            handler,
            tmp_path,
            monkeypatch,
            addresses={"postgres": ["172.18.0.2"]},
            url="http://postgres:5432/x",
        )


@pytest.mark.parametrize(
    ("location", "message"),
    [
        ("http://redis:6379/", "endereço público"),
        ("https://www.youtube.com/watch?v=abc", "YouTube"),
    ],
)
def test_redirect_cannot_reach_internal_network_or_youtube(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, location: str, message: str
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.url.host == "acervo.example"
        return httpx2.Response(302, headers={"location": location})

    with pytest.raises(CatalogPermanentError, match=message):
        fetch_with(handler, tmp_path, monkeypatch, addresses={"redis": ["172.18.0.3"]})


def test_redirect_to_public_host_is_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.host == "acervo.example":
            return httpx2.Response(302, headers={"location": "https://cdn.example/a.mp4"})
        return httpx2.Response(200, content=b"x")

    assert fetch_with(handler, tmp_path, monkeypatch)[1] == 1


def test_endless_redirects_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(CatalogPermanentError, match="redirecionamentos"):
        fetch_with(
            lambda _: httpx2.Response(302, headers={"location": "https://acervo.example/b"}),
            tmp_path,
            monkeypatch,
        )


def test_oversized_download_is_stopped_and_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(CatalogPermanentError, match="tamanho máximo"):
        fetch_with(
            lambda _: httpx2.Response(200, content=b"x" * 2000),
            tmp_path,
            monkeypatch,
        )
    assert not (tmp_path / "saida.mp4").exists()


@pytest.mark.parametrize("status", [401, 402, 403, 404])
def test_restricted_links_are_not_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    with pytest.raises(CatalogPermanentError, match="recusou"):
        fetch_with(lambda _: httpx2.Response(status), tmp_path, monkeypatch)


@pytest.mark.parametrize("status", [429, 500, 503])
def test_temporary_server_errors_are_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    with pytest.raises(CatalogTransientError):
        fetch_with(lambda _: httpx2.Response(status), tmp_path, monkeypatch)
