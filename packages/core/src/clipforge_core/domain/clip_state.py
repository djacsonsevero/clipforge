"""Máquina de estados do corte (docs/adr/0005 e docs/04, seção 4.2)."""

from clipforge_core.domain.enums import ClipStatus
from clipforge_core.domain.video_state import InvalidTransitionError

ALLOWED_TRANSITIONS: dict[ClipStatus, frozenset[ClipStatus]] = {
    ClipStatus.EDITING: frozenset({ClipStatus.RENDERED, ClipStatus.FAILED}),
    ClipStatus.RENDERED: frozenset({ClipStatus.READY_FOR_REVIEW, ClipStatus.FAILED}),
    ClipStatus.READY_FOR_REVIEW: frozenset(
        {ClipStatus.APPROVED, ClipStatus.REJECTED, ClipStatus.EDITING}
    ),
    ClipStatus.APPROVED: frozenset({ClipStatus.SCHEDULED}),
    # Publicação que falhou devolve o corte aprovado: tenta-se de novo sem renderizar.
    ClipStatus.SCHEDULED: frozenset({ClipStatus.PUBLISHED, ClipStatus.FAILED, ClipStatus.APPROVED}),
    ClipStatus.PUBLISHED: frozenset(),
    # Gerar de novo, depois de corrigir a causa.
    ClipStatus.REJECTED: frozenset({ClipStatus.EDITING}),
    ClipStatus.FAILED: frozenset({ClipStatus.EDITING}),
}


def advance_clip(current: ClipStatus, *path: ClipStatus) -> ClipStatus:
    """Percorre os estados indicados e recusa qualquer passo fora da tabela."""
    for target in path:
        if target not in ALLOWED_TRANSITIONS[current]:
            raise InvalidTransitionError(f"{current} -> {target}")
        current = target
    return current
