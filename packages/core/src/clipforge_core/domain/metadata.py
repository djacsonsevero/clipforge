"""Metadados do corte: títulos, descrição com crédito e medidor de autenticidade (docs/adr/0014).

Tudo determinístico a partir do que já foi conferido: a descrição não é texto livre de IA.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from clipforge_core.domain.editing import clean_overlay_text

# Limites do YouTube.
MAX_TITLE_CHARS = 100
MAX_DESCRIPTION_CHARS = 5000
MAX_TITLE_OPTIONS = 5
# Medidor de autenticidade: comparação com os cortes recentes do mesmo canal.
RECENT_WINDOW = 20
SIMILAR_TITLE = 0.6
MAX_SAME_EPISODE = 3
MAX_SAME_PROGRAM_SHARE = 0.6
WORD = re.compile(r"\w+")
STOPWORDS = frozenset(
    "a o as os um uma de da do das dos e é em no na nos nas que com por para se sua seu "
    "ele ela eles elas isso esse essa este esta como mais mas ao à".split()
)


def title_options(main: str, alternatives: Sequence[str]) -> list[str]:
    """O título principal primeiro; sem vazios, repetidos ou títulos acima do limite do YouTube."""
    seen: dict[str, str] = {}
    for title in [main, *alternatives]:
        clean = clean_overlay_text(title, max_length=MAX_TITLE_CHARS)
        key = clean.casefold()
        if clean and key not in seen:
            seen[key] = clean
    return list(seen.values())[:MAX_TITLE_OPTIONS]


@dataclass(frozen=True)
class Credit:
    program: str
    episode: str
    episode_url: str | None
    license_line: str


def build_description(
    *,
    summary: str | None,
    chapters_text: str,
    credit: Credit,
    disclaimer: str | None,
    call_to_action: str | None,
) -> str:
    """Resumo, capítulos, crédito ao original e aviso, dentro do limite do YouTube.

    O crédito vem antes da chamada para ação: se algo precisar ser cortado, é o final.
    """
    parts: list[str] = []
    if summary:
        parts.append(clean_overlay_text(summary, max_length=600))
    if chapters_text:
        parts.append("Capítulos:\n" + chapters_text)
    credit_lines = [f"Trecho do episódio “{credit.episode}”, de {credit.program}."]
    if credit.episode_url:
        credit_lines.append(f"Episódio completo: {credit.episode_url}")
    credit_lines.append(credit.license_line)
    parts.append("\n".join(credit_lines))
    if disclaimer:
        parts.append(disclaimer)
    if call_to_action:
        parts.append(clean_overlay_text(call_to_action, max_length=300))
    text = "\n\n".join(parts)
    return text if len(text) <= MAX_DESCRIPTION_CHARS else text[: MAX_DESCRIPTION_CHARS - 1] + "…"


# Autenticidade


@dataclass(frozen=True)
class RecentClip:
    title: str
    source_video_id: str
    program: str


@dataclass
class AuthenticityReport:
    score: int
    warnings: list[str] = field(default_factory=list)
    compared: int = 0

    def as_dict(self) -> dict[str, object]:
        return {"score": self.score, "warnings": self.warnings, "compared": self.compared}


def _keywords(text: str) -> set[str]:
    return {
        word for word in WORD.findall(text.casefold()) if word not in STOPWORDS and len(word) > 2
    }


def title_similarity(first: str, second: str) -> float:
    """Jaccard das palavras significativas: 1 é o mesmo título, 0 nada em comum."""
    a, b = _keywords(first), _keywords(second)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def authenticity(
    title: str, source_video_id: str, program: str, recent: Sequence[RecentClip]
) -> AuthenticityReport:
    """Repetição demais (títulos parecidos, o mesmo episódio, um programa só) acende o risco E3.

    É um alerta para a revisão humana, não uma regra que bloqueia.
    """
    window = list(recent)[:RECENT_WINDOW]
    report = AuthenticityReport(score=100, compared=len(window))
    if not window:
        return report
    closest = max(window, key=lambda item: title_similarity(title, item.title))
    similarity = title_similarity(title, closest.title)
    if similarity >= SIMILAR_TITLE:
        report.score -= 35
        report.warnings.append(
            f"Título parecido com um corte recente ({similarity:.0%}): “{closest.title}”."
        )
    same_episode = sum(1 for item in window if item.source_video_id == source_video_id)
    if same_episode >= MAX_SAME_EPISODE:
        report.score -= 25
        report.warnings.append(
            f"Já há {same_episode} cortes recentes deste mesmo episódio; varie a origem."
        )
    same_program = sum(1 for item in window if item.program == program) + 1
    share = same_program / (len(window) + 1)
    if len(window) >= 4 and share > MAX_SAME_PROGRAM_SHARE:
        report.score -= 20
        report.warnings.append(
            f"{share:.0%} dos cortes recentes são de {program}; diversifique os programas."
        )
    report.score = max(report.score, 0)
    return report
