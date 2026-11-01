from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from clipforge_core.domain.enums import (
    LicenseType,
    PlatformLicense,
    SourceCategory,
    VideoStatus,
)
from clipforge_core.domain.permissions import DenialReason, evaluate_video_license
from clipforge_core.domain.relevance import RelevanceInput, pre_score
from clipforge_core.domain.video_state import (
    ALLOWED_TRANSITIONS,
    InvalidTransitionError,
    advance,
)
from clipforge_core.services.quota import youtube_quota_day
from clipforge_worker.runner import MAX_RETRY_SECONDS, retry_delay

NOW = datetime(2026, 11, 1, 12, tzinfo=UTC)
CC = PlatformLicense.CREATIVE_COMMONS
STANDARD = PlatformLicense.STANDARD


def data(**overrides: object) -> RelevanceInput:
    values: dict = {
        "title": "Um vídeo",
        "description": "",
        "tags": (),
        "category": SourceCategory.RELIGION,
        "duration_seconds": 1800,
        "published_at": NOW,
    }
    return RelevanceInput(**{**values, **overrides})


@pytest.mark.parametrize("license_type", [LicenseType.OWN_CONTENT, LicenseType.EXPLICIT_PERMISSION])
@pytest.mark.parametrize("platform", [STANDARD, CC, None])
def test_direct_grant_does_not_depend_on_platform_license(
    license_type: LicenseType, platform: PlatformLicense | None
) -> None:
    decision = evaluate_video_license(license_type, platform, licensed_content=True)
    assert decision.allowed is True
    assert decision.license_type is license_type


@pytest.mark.parametrize(
    "license_type",
    [LicenseType.CC_BY, LicenseType.CC_BY_SA, LicenseType.CC0, LicenseType.PUBLIC_DOMAIN],
)
@pytest.mark.parametrize("platform", [STANDARD, None])
def test_public_license_source_does_not_release_video_without_the_label(
    license_type: LicenseType, platform: PlatformLicense | None
) -> None:
    decision = evaluate_video_license(license_type, platform, licensed_content=False)
    assert decision.allowed is False
    assert decision.reason is DenialReason.VIDEO_LICENSE_MISMATCH
    assert decision.license_type is LicenseType.STANDARD_COPYRIGHT


def test_video_claimed_by_partner_is_not_released_by_a_public_license() -> None:
    decision = evaluate_video_license(LicenseType.CC_BY, CC, licensed_content=True)
    assert decision.allowed is False
    assert decision.reason is DenialReason.VIDEO_CLAIMED_BY_PARTNER


@pytest.mark.parametrize("license_type", [LicenseType.CC0, LicenseType.PUBLIC_DOMAIN])
def test_youtube_cc_label_narrows_broader_licenses_to_cc_by(license_type: LicenseType) -> None:
    decision = evaluate_video_license(license_type, CC, licensed_content=False)
    assert decision.allowed is True
    assert decision.license_type is LicenseType.CC_BY


def test_share_alike_stays_more_restrictive_than_the_label() -> None:
    decision = evaluate_video_license(LicenseType.CC_BY_SA, CC, licensed_content=False)
    assert decision.license_type is LicenseType.CC_BY_SA


def test_discovery_paths_are_valid() -> None:
    assert (
        advance(VideoStatus.DISCOVERED, VideoStatus.AUTHORIZED, VideoStatus.AWAITING_ASSET)
        is VideoStatus.AWAITING_ASSET
    )
    assert advance(VideoStatus.AWAITING_ASSET, VideoStatus.DOWNLOADING) is VideoStatus.DOWNLOADING


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (VideoStatus.DISCOVERED, VideoStatus.DOWNLOADING),
        (VideoStatus.DISCOVERED, VideoStatus.AWAITING_ASSET),
        (VideoStatus.REJECTED, VideoStatus.DOWNLOADING),
        (VideoStatus.REJECTED, VideoStatus.AWAITING_ASSET),
        (VideoStatus.FAILED, VideoStatus.TRANSCRIBING),
    ],
)
def test_skipping_the_gate_is_refused(current: VideoStatus, target: VideoStatus) -> None:
    with pytest.raises(InvalidTransitionError):
        advance(current, target)


def test_every_status_has_a_transition_entry() -> None:
    assert set(ALLOWED_TRANSITIONS) == set(VideoStatus)


def test_score_stays_in_range_and_marks_pending_factors() -> None:
    result = pre_score(data(), now=NOW)
    assert 0 <= result.score <= 100
    assert result.breakdown["stage"] == "metadata"
    assert set(result.breakdown["pending"]) == {
        "audio_quality",
        "speech_presence",
        "information_density",
    }


def test_maximum_input_does_not_exceed_100() -> None:
    title = "Deus Jesus Bíblia igreja profecia segredo verdade debate?"
    assert pre_score(data(title=title, description=title), now=NOW).score <= 100


def test_theme_ignores_accents_and_case() -> None:
    with_accent = pre_score(data(title="A RELIGIÃO e a BÍBLIA"), now=NOW)
    plain = pre_score(data(title="a religiao e a biblia"), now=NOW)
    assert with_accent.breakdown["theme"] == plain.breakdown["theme"] > 30


def test_keyword_matching_does_not_hit_parts_of_words() -> None:
    assert (
        pre_score(data(title="Santoro", category=SourceCategory.OTHER), now=NOW).breakdown["theme"]
        == 0
    )


def test_longer_videos_score_better_for_clipping() -> None:
    short = pre_score(data(duration_seconds=60), now=NOW).breakdown["duration"]
    long = pre_score(data(duration_seconds=1800), now=NOW).breakdown["duration"]
    assert long > short


@pytest.mark.parametrize("duration", [None, 0])
def test_missing_duration_scores_zero(duration: int | None) -> None:
    assert pre_score(data(duration_seconds=duration), now=NOW).breakdown["duration"] == 0


def test_novelty_decays_with_age() -> None:
    new = pre_score(data(), now=NOW).breakdown["novelty"]
    old = pre_score(data(published_at=NOW - timedelta(days=180)), now=NOW).breakdown["novelty"]
    ancient = pre_score(data(published_at=NOW - timedelta(days=9000)), now=NOW).breakdown["novelty"]
    assert new == 100
    assert old == 50
    assert ancient == 10


def test_quota_day_turns_at_pacific_midnight() -> None:
    pacific = ZoneInfo("America/Los_Angeles")
    before = datetime(2026, 11, 1, 23, 59, tzinfo=pacific)
    after = datetime(2026, 11, 2, 0, 1, tzinfo=pacific)
    assert youtube_quota_day(before.astimezone(UTC)).day == 1
    assert youtube_quota_day(after.astimezone(UTC)).day == 2


def test_retry_delay_grows_and_is_capped() -> None:
    assert 30 <= retry_delay(1) <= 37.5
    assert 60 <= retry_delay(2) <= 75
    assert retry_delay(30) <= MAX_RETRY_SECONDS * 1.25
