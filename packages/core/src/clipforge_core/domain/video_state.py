"""Máquina de estados do vídeo-fonte (docs/adr/0005-duas-maquinas-de-estado.md)."""

from clipforge_core.domain.enums import VideoStatus

ALLOWED_TRANSITIONS: dict[VideoStatus, frozenset[VideoStatus]] = {
    VideoStatus.DISCOVERED: frozenset({VideoStatus.AUTHORIZED, VideoStatus.REJECTED}),
    VideoStatus.AUTHORIZED: frozenset({VideoStatus.AWAITING_ASSET, VideoStatus.DOWNLOADING}),
    # Um vídeo pode perder ou ganhar a licença declarada enquanto ainda não tem arquivo.
    VideoStatus.AWAITING_ASSET: frozenset({VideoStatus.DOWNLOADING, VideoStatus.REJECTED}),
    VideoStatus.REJECTED: frozenset({VideoStatus.AUTHORIZED}),
    VideoStatus.DOWNLOADING: frozenset({VideoStatus.DOWNLOADED, VideoStatus.FAILED}),
    VideoStatus.DOWNLOADED: frozenset({VideoStatus.TRANSCRIBING, VideoStatus.FAILED}),
    VideoStatus.TRANSCRIBING: frozenset({VideoStatus.TRANSCRIBED, VideoStatus.FAILED}),
    VideoStatus.TRANSCRIBED: frozenset({VideoStatus.ANALYZING}),
    # Volta a TRANSCRIBED quando o orçamento de IA acaba no meio: a análise continua depois.
    VideoStatus.ANALYZING: frozenset(
        {VideoStatus.CANDIDATES_FOUND, VideoStatus.FAILED, VideoStatus.TRANSCRIBED}
    ),
    # Nova análise, por exemplo depois de mudar o perfil do canal.
    VideoStatus.CANDIDATES_FOUND: frozenset({VideoStatus.ANALYZING}),
    # Só por pedido de uma pessoa: de volta à etapa de onde dá para continuar.
    VideoStatus.FAILED: frozenset(
        {VideoStatus.DOWNLOADED, VideoStatus.AWAITING_ASSET, VideoStatus.TRANSCRIBED}
    ),
}


class InvalidTransitionError(ValueError):
    pass


def advance(current: VideoStatus, *path: VideoStatus) -> VideoStatus:
    """Percorre os estados indicados e recusa qualquer passo fora da tabela."""
    for target in path:
        if target not in ALLOWED_TRANSITIONS[current]:
            raise InvalidTransitionError(f"{current} -> {target}")
        current = target
    return current
