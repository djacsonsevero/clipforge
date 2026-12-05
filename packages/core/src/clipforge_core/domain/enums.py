from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "admin"
    REVIEWER = "reviewer"


class PermissionStatus(StrEnum):
    PENDING = "PENDING"
    AUTHORIZED = "AUTHORIZED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    UNKNOWN = "UNKNOWN"


class LicenseType(StrEnum):
    OWN_CONTENT = "OWN_CONTENT"
    EXPLICIT_PERMISSION = "EXPLICIT_PERMISSION"
    PUBLIC_DOMAIN = "PUBLIC_DOMAIN"
    CC0 = "CC0"
    CC_BY = "CC_BY"
    CC_BY_SA = "CC_BY_SA"
    CC_BY_NC = "CC_BY_NC"
    CC_BY_NC_SA = "CC_BY_NC_SA"
    CC_BY_ND = "CC_BY_ND"
    CC_BY_NC_ND = "CC_BY_NC_ND"
    STANDARD_COPYRIGHT = "STANDARD_COPYRIGHT"
    UNKNOWN = "UNKNOWN"


class SourceCategory(StrEnum):
    RELIGION = "RELIGION"
    SPIRITUALITY = "SPIRITUALITY"
    HISTORY_OF_RELIGIONS = "HISTORY_OF_RELIGIONS"
    RELIGIOUS_PHILOSOPHY = "RELIGIOUS_PHILOSOPHY"
    RELIGIOUS_DEBATES = "RELIGIOUS_DEBATES"
    MYSTERIES = "MYSTERIES"
    CONSPIRACY_THEORIES = "CONSPIRACY_THEORIES"
    HISTORICAL_EVENTS = "HISTORICAL_EVENTS"
    INTERVIEWS_PODCASTS = "INTERVIEWS_PODCASTS"
    OTHER = "OTHER"


class SourcePlatform(StrEnum):
    YOUTUBE = "YOUTUBE"
    INTERNET_ARCHIVE = "INTERNET_ARCHIVE"
    WIKIMEDIA_COMMONS = "WIKIMEDIA_COMMONS"
    OTHER = "OTHER"


class PlatformLicense(StrEnum):
    STANDARD = "STANDARD"
    CREATIVE_COMMONS = "CREATIVE_COMMONS"


class VideoStatus(StrEnum):
    DISCOVERED = "DISCOVERED"
    AUTHORIZED = "AUTHORIZED"
    AWAITING_ASSET = "AWAITING_ASSET"
    DOWNLOADING = "DOWNLOADING"
    DOWNLOADED = "DOWNLOADED"
    TRANSCRIBING = "TRANSCRIBING"
    TRANSCRIBED = "TRANSCRIBED"
    ANALYZING = "ANALYZING"
    CANDIDATES_FOUND = "CANDIDATES_FOUND"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


class ClipStatus(StrEnum):
    """Ciclo do corte, separado do vídeo-fonte (docs/adr/0005)."""

    EDITING = "EDITING"
    RENDERED = "RENDERED"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    APPROVED = "APPROVED"
    SCHEDULED = "SCHEDULED"
    PUBLISHED = "PUBLISHED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    RETRYING = "RETRYING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class AssetKind(StrEnum):
    ORIGINAL = "original"
    AUDIO = "audio"


class AcquisitionMethod(StrEnum):
    MANUAL_UPLOAD = "manual_upload"
    DIRECT_URL = "direct_url"
    # Gerado aqui a partir de outro arquivo, como o áudio extraído de um vídeo.
    DERIVED = "derived"


class EditingPreset(StrEnum):
    CLEAN = "CLEAN"
    DYNAMIC = "DYNAMIC"
    DOCUMENTARY = "DOCUMENTARY"
    DEBATE = "DEBATE"
    CONSPIRACY = "CONSPIRACY"


class ThumbnailTemplate(StrEnum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"
    E = "E"


class MomentType(StrEnum):
    REVELATION = "REVELATION"
    CONFLICT = "CONFLICT"
    QUESTION = "QUESTION"
    STORY = "STORY"
    INSIGHT = "INSIGHT"
    EXPLANATION = "EXPLANATION"
    EMOTION = "EMOTION"
    HUMOR = "HUMOR"
    OTHER = "OTHER"


class CandidateStatus(StrEnum):
    # Passou na validação e no score mínimo: segue para edição e revisão.
    PROPOSED = "PROPOSED"
    # Score baixo ou incompleto: fica registrado para calibrar o score.
    DISCARDED = "DISCARDED"
    # Categoria bloqueada pela política de conteúdo.
    BLOCKED = "BLOCKED"


class CandidateTier(StrEnum):
    EXCELLENT = "EXCELLENT"
    VERY_GOOD = "VERY_GOOD"
    GOOD = "GOOD"
    ACCEPTABLE = "ACCEPTABLE"
    BELOW_MINIMUM = "BELOW_MINIMUM"


class ClaimKind(StrEnum):
    """Classifica e sinaliza; não atesta verdade (docs/01, A10)."""

    CLAIM = "CLAIM"
    OPINION = "OPINION"
    FACT = "FACT"
    SPECULATION = "SPECULATION"
    UNVERIFIED = "UNVERIFIED"


class SensitivityCategory(StrEnum):
    """Tema religioso ou controverso, por si só, nunca é uma categoria (docs/01, A11)."""

    SEXUAL_CONTENT_MINORS = "SEXUAL_CONTENT_MINORS"
    SEXUAL_CONTENT = "SEXUAL_CONTENT"
    GRAPHIC_VIOLENCE = "GRAPHIC_VIOLENCE"
    HATE_SPEECH = "HATE_SPEECH"
    HARASSMENT = "HARASSMENT"
    SELF_HARM = "SELF_HARM"
    DANGEROUS_ACTS = "DANGEROUS_ACTS"
    HEALTH_MISINFORMATION = "HEALTH_MISINFORMATION"
    PERSONAL_DATA = "PERSONAL_DATA"


class PolicyAction(StrEnum):
    ALLOW = "allow"
    FLAG = "flag"
    BLOCK = "block"


class LlmCallStatus(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    REFUSED = "REFUSED"
    TRUNCATED = "TRUNCATED"
