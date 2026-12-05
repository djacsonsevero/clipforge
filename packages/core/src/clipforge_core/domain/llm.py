"""Interface de um modelo de linguagem com saída estruturada (docs/adr/0009).

O domínio não conhece SDKs: o adaptador de cada fornecedor fica em packages/ai e devolve sempre
o JSON já interpretado, o uso de tokens e o custo calculado pela tabela de preços dele.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from clipforge_core.domain.catalog import CatalogError, CatalogPermanentError, CatalogTransientError
from clipforge_core.domain.enums import LlmCallStatus


@dataclass(frozen=True)
class LLMRequest:
    model: str
    purpose: str
    # Instruções estáveis: vêm primeiro, para o cache de prompt do fornecedor funcionar.
    system: str
    # Conteúdo variável e não confiável, como a transcrição.
    user: str
    schema: dict[str, Any]
    effort: str = "medium"
    max_tokens: int = 16000


@dataclass(frozen=True)
class LLMResponse:
    provider: str
    # O modelo que de fato respondeu, que pode ser o de reserva em caso de recusa.
    model: str
    status: LlmCallStatus
    # None quando a resposta foi recusada ou cortada antes de terminar o JSON.
    data: dict[str, Any] | None
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


class LLMProvider(Protocol):
    name: str

    def complete(self, request: LLMRequest) -> LLMResponse: ...


class LLMTransientError(CatalogTransientError):
    """Limite de taxa, sobrecarga ou falha de rede: o job tenta de novo mais tarde."""


class LLMPermanentError(CatalogPermanentError):
    """Chave recusada, modelo inexistente ou pedido inválido: repetir não adianta."""


class BudgetExceededError(CatalogError):
    """O limite diário ou mensal de gasto foi atingido: o trabalho pausa, não falha."""
