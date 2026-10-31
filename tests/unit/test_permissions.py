"""O portão de permissão é a regra legal central do produto: cada caminho precisa de teste."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from clipforge_core.domain.enums import LicenseType, PermissionStatus
from clipforge_core.domain.permissions import (
    LICENSE_RULES,
    DenialReason,
    PermissionFacts,
    effective_status,
    evaluate_permission,
)

NOW = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)

AUTHORIZED = PermissionFacts(
    status=PermissionStatus.AUTHORIZED,
    license_type=LicenseType.EXPLICIT_PERMISSION,
    valid_from=None,
    valid_until=None,
    allows_commercial_use=True,
    allows_derivatives=True,
    requires_attribution=False,
    share_alike_accepted=False,
)


def decide(facts: PermissionFacts | None, *, monetized: bool = True, archived: bool = False):
    return evaluate_permission(
        facts, channel_is_monetized=monetized, now=NOW, source_archived=archived
    )


def test_fully_authorized_is_allowed() -> None:
    decision = decide(AUTHORIZED)
    assert decision.allowed is True
    assert decision.reason is None


def test_missing_record_is_denied() -> None:
    decision = decide(None)
    assert decision.allowed is False
    assert decision.reason is DenialReason.NO_PERMISSION_RECORD
    assert decision.effective_status is PermissionStatus.UNKNOWN


@pytest.mark.parametrize(
    "status", [s for s in PermissionStatus if s not in {PermissionStatus.AUTHORIZED}]
)
def test_every_status_other_than_authorized_is_denied(status: PermissionStatus) -> None:
    decision = decide(replace(AUTHORIZED, status=status))
    assert decision.allowed is False


def test_archived_source_is_denied_even_when_authorized() -> None:
    assert decide(AUTHORIZED, archived=True).reason is DenialReason.SOURCE_ARCHIVED


def test_expired_authorization_is_denied() -> None:
    facts = replace(AUTHORIZED, valid_until=NOW - timedelta(seconds=1))
    decision = decide(facts)
    assert decision.reason is DenialReason.EXPIRED
    assert decision.effective_status is PermissionStatus.EXPIRED


def test_authorization_expiring_exactly_now_is_denied() -> None:
    assert decide(replace(AUTHORIZED, valid_until=NOW)).reason is DenialReason.EXPIRED


def test_authorization_valid_until_later_is_allowed() -> None:
    assert decide(replace(AUTHORIZED, valid_until=NOW + timedelta(days=1))).allowed is True


def test_authorization_not_started_is_denied() -> None:
    facts = replace(AUTHORIZED, valid_from=NOW + timedelta(days=1))
    assert decide(facts).reason is DenialReason.NOT_YET_VALID


def test_naive_datetime_is_rejected() -> None:
    with pytest.raises(ValueError):
        evaluate_permission(AUTHORIZED, channel_is_monetized=True, now=datetime(2026, 1, 1))


def test_every_license_has_a_rule() -> None:
    assert set(LICENSE_RULES) == set(LicenseType)


def license_facts(license_type: LicenseType, **overrides: bool) -> PermissionFacts:
    rule = LICENSE_RULES[license_type]
    return replace(
        AUTHORIZED,
        license_type=license_type,
        allows_commercial_use=rule.commercial,
        allows_derivatives=rule.derivatives,
        requires_attribution=rule.attribution,
        **overrides,
    )


@pytest.mark.parametrize(
    ("license_type", "attribution"),
    [
        (LicenseType.OWN_CONTENT, False),
        (LicenseType.PUBLIC_DOMAIN, False),
        (LicenseType.CC0, False),
        (LicenseType.CC_BY, True),
    ],
)
def test_licenses_usable_on_a_monetized_channel(
    license_type: LicenseType, attribution: bool
) -> None:
    decision = decide(license_facts(license_type))
    assert decision.allowed is True
    assert decision.requires_attribution is attribution


@pytest.mark.parametrize("license_type", [LicenseType.UNKNOWN, LicenseType.STANDARD_COPYRIGHT])
def test_licenses_that_grant_nothing_are_denied(license_type: LicenseType) -> None:
    assert decide(license_facts(license_type)).reason is DenialReason.LICENSE_NOT_USABLE


@pytest.mark.parametrize("license_type", [LicenseType.CC_BY_ND, LicenseType.CC_BY_NC_ND])
@pytest.mark.parametrize("monetized", [True, False])
def test_no_derivatives_blocks_clips_always(license_type: LicenseType, monetized: bool) -> None:
    decision = decide(license_facts(license_type), monetized=monetized)
    assert decision.reason is DenialReason.DERIVATIVES_NOT_ALLOWED


def test_record_flags_cannot_override_a_no_derivatives_license() -> None:
    facts = replace(license_facts(LicenseType.CC_BY_ND), allows_derivatives=True)
    assert decide(facts).reason is DenialReason.DERIVATIVES_NOT_ALLOWED


def test_non_commercial_is_blocked_only_on_monetized_channels() -> None:
    facts = license_facts(LicenseType.CC_BY_NC)
    assert decide(facts, monetized=True).reason is DenialReason.COMMERCIAL_USE_NOT_ALLOWED
    assert decide(facts, monetized=False).allowed is True


def test_record_flags_cannot_override_a_non_commercial_license() -> None:
    facts = replace(license_facts(LicenseType.CC_BY_NC), allows_commercial_use=True)
    assert decide(facts).reason is DenialReason.COMMERCIAL_USE_NOT_ALLOWED


def test_share_alike_requires_explicit_acceptance() -> None:
    assert decide(license_facts(LicenseType.CC_BY_SA)).reason is (
        DenialReason.SHARE_ALIKE_NOT_ACCEPTED
    )
    accepted = decide(license_facts(LicenseType.CC_BY_SA, share_alike_accepted=True))
    assert accepted.allowed is True
    assert accepted.requires_share_alike is True


def test_explicit_permission_without_derivatives_is_denied() -> None:
    facts = replace(AUTHORIZED, allows_derivatives=False)
    assert decide(facts).reason is DenialReason.DERIVATIVES_NOT_ALLOWED


def test_explicit_permission_without_commercial_use_depends_on_channel() -> None:
    facts = replace(AUTHORIZED, allows_commercial_use=False)
    assert decide(facts, monetized=True).reason is DenialReason.COMMERCIAL_USE_NOT_ALLOWED
    assert decide(facts, monetized=False).allowed is True


def test_explicit_permission_attribution_comes_from_the_record() -> None:
    assert decide(replace(AUTHORIZED, requires_attribution=True)).requires_attribution is True


def test_effective_status_without_record_is_unknown() -> None:
    assert effective_status(None, NOW) is PermissionStatus.UNKNOWN


def test_rejected_stays_rejected_after_expiry_date() -> None:
    facts = replace(
        AUTHORIZED, status=PermissionStatus.REJECTED, valid_until=NOW - timedelta(days=1)
    )
    assert effective_status(facts, NOW) is PermissionStatus.REJECTED
