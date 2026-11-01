"""Portão de permissão: decide se um material pode ser usado. Sem registro válido, nega."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from clipforge_core.domain.enums import LicenseType, PermissionStatus, PlatformLicense


class DenialReason(StrEnum):
    SOURCE_ARCHIVED = "SOURCE_ARCHIVED"
    NO_PERMISSION_RECORD = "NO_PERMISSION_RECORD"
    STATUS_NOT_AUTHORIZED = "STATUS_NOT_AUTHORIZED"
    NOT_YET_VALID = "NOT_YET_VALID"
    EXPIRED = "EXPIRED"
    LICENSE_NOT_USABLE = "LICENSE_NOT_USABLE"
    DERIVATIVES_NOT_ALLOWED = "DERIVATIVES_NOT_ALLOWED"
    COMMERCIAL_USE_NOT_ALLOWED = "COMMERCIAL_USE_NOT_ALLOWED"
    SHARE_ALIKE_NOT_ACCEPTED = "SHARE_ALIKE_NOT_ACCEPTED"
    VIDEO_LICENSE_MISMATCH = "VIDEO_LICENSE_MISMATCH"
    VIDEO_CLAIMED_BY_PARTNER = "VIDEO_CLAIMED_BY_PARTNER"


@dataclass(frozen=True)
class LicenseRule:
    usable: bool = True
    derivatives: bool = True
    commercial: bool = True
    attribution: bool = True
    share_alike: bool = False


# Matriz conservadora de docs/01-analise-de-requisitos.md; não substitui orientação jurídica.
# Em EXPLICIT_PERMISSION, o que vale são os termos gravados no registro da permissão.
LICENSE_RULES: dict[LicenseType, LicenseRule] = {
    LicenseType.OWN_CONTENT: LicenseRule(attribution=False),
    LicenseType.EXPLICIT_PERMISSION: LicenseRule(),
    LicenseType.PUBLIC_DOMAIN: LicenseRule(attribution=False),
    LicenseType.CC0: LicenseRule(attribution=False),
    LicenseType.CC_BY: LicenseRule(),
    LicenseType.CC_BY_SA: LicenseRule(share_alike=True),
    LicenseType.CC_BY_NC: LicenseRule(commercial=False),
    LicenseType.CC_BY_NC_SA: LicenseRule(commercial=False, share_alike=True),
    LicenseType.CC_BY_ND: LicenseRule(derivatives=False),
    LicenseType.CC_BY_NC_ND: LicenseRule(derivatives=False, commercial=False),
    LicenseType.STANDARD_COPYRIGHT: LicenseRule(usable=False, derivatives=False, commercial=False),
    LicenseType.UNKNOWN: LicenseRule(usable=False, derivatives=False, commercial=False),
}


@dataclass(frozen=True)
class PermissionFacts:
    status: PermissionStatus
    license_type: LicenseType
    valid_from: datetime | None
    valid_until: datetime | None
    allows_commercial_use: bool
    allows_derivatives: bool
    requires_attribution: bool
    share_alike_accepted: bool


@dataclass(frozen=True)
class PermissionDecision:
    allowed: bool
    effective_status: PermissionStatus
    reason: DenialReason | None = None
    requires_attribution: bool = False
    requires_share_alike: bool = False


def effective_status(facts: PermissionFacts | None, now: datetime) -> PermissionStatus:
    """Uma autorização vencida conta como EXPIRED mesmo antes de alguém atualizar o registro."""
    if facts is None:
        return PermissionStatus.UNKNOWN
    expired = facts.valid_until is not None and facts.valid_until <= now
    if facts.status is PermissionStatus.AUTHORIZED and expired:
        return PermissionStatus.EXPIRED
    return facts.status


def evaluate_permission(
    facts: PermissionFacts | None,
    *,
    channel_is_monetized: bool,
    now: datetime,
    source_archived: bool = False,
) -> PermissionDecision:
    if now.tzinfo is None:
        raise ValueError("now precisa ter fuso horário")

    status = effective_status(facts, now)

    def deny(reason: DenialReason) -> PermissionDecision:
        return PermissionDecision(allowed=False, effective_status=status, reason=reason)

    if source_archived:
        return deny(DenialReason.SOURCE_ARCHIVED)
    if facts is None:
        return deny(DenialReason.NO_PERMISSION_RECORD)
    if status is PermissionStatus.EXPIRED:
        return deny(DenialReason.EXPIRED)
    if status is not PermissionStatus.AUTHORIZED:
        return deny(DenialReason.STATUS_NOT_AUTHORIZED)
    if facts.valid_from is not None and facts.valid_from > now:
        return deny(DenialReason.NOT_YET_VALID)

    rule = LICENSE_RULES[facts.license_type]
    if not rule.usable:
        return deny(DenialReason.LICENSE_NOT_USABLE)
    # Vale sempre o mais restritivo entre a licença e o registro.
    if not (rule.derivatives and facts.allows_derivatives):
        return deny(DenialReason.DERIVATIVES_NOT_ALLOWED)
    if channel_is_monetized and not (rule.commercial and facts.allows_commercial_use):
        return deny(DenialReason.COMMERCIAL_USE_NOT_ALLOWED)
    if rule.share_alike and not facts.share_alike_accepted:
        return deny(DenialReason.SHARE_ALIKE_NOT_ACCEPTED)

    return PermissionDecision(
        allowed=True,
        effective_status=status,
        requires_attribution=rule.attribution or facts.requires_attribution,
        requires_share_alike=rule.share_alike,
    )


# O próprio titular autorizou: o selo de licença do vídeo na plataforma não muda esse acordo.
DIRECT_GRANT_LICENSES = frozenset({LicenseType.OWN_CONTENT, LicenseType.EXPLICIT_PERMISSION})
# O selo Creative Commons do YouTube é CC BY: exige crédito, ao contrário de CC0 e domínio público.
LICENSES_NARROWED_TO_CC_BY = frozenset({LicenseType.PUBLIC_DOMAIN, LicenseType.CC0})


@dataclass(frozen=True)
class VideoLicenseDecision:
    allowed: bool
    license_type: LicenseType
    reason: DenialReason | None = None


def evaluate_video_license(
    source_license: LicenseType,
    platform_license: PlatformLicense | None,
    *,
    licensed_content: bool,
) -> VideoLicenseDecision:
    """Vale o mais restritivo: uma fonte CC não libera um vídeo que não declara essa licença."""
    if source_license in DIRECT_GRANT_LICENSES:
        return VideoLicenseDecision(allowed=True, license_type=source_license)
    if platform_license is not PlatformLicense.CREATIVE_COMMONS:
        return VideoLicenseDecision(
            allowed=False,
            license_type=LicenseType.STANDARD_COPYRIGHT,
            reason=DenialReason.VIDEO_LICENSE_MISMATCH,
        )
    if licensed_content:
        return VideoLicenseDecision(
            allowed=False,
            license_type=source_license,
            reason=DenialReason.VIDEO_CLAIMED_BY_PARTNER,
        )
    if source_license in LICENSES_NARROWED_TO_CC_BY:
        return VideoLicenseDecision(allowed=True, license_type=LicenseType.CC_BY)
    return VideoLicenseDecision(allowed=True, license_type=source_license)
