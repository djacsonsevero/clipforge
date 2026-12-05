"""Preço por milhão de tokens, em dólares, da API da Anthropic.

Fonte: tabela de modelos e preços da documentação da Claude API, consultada em 05/12/2026
(https://platform.claude.com/docs/en/about-claude/pricing). Escrever no cache custa 1,25 vez a
entrada. Um modelo fora da tabela é cobrado pelo maior preço conhecido: o controle de orçamento
prefere pausar cedo a estourar o limite.
"""

from dataclasses import dataclass
from decimal import Decimal

MILLION = Decimal(1_000_000)
CACHE_WRITE_MULTIPLIER = Decimal("1.25")


@dataclass(frozen=True)
class Price:
    input: Decimal
    output: Decimal
    cache_read: Decimal
    # Alguns modelos mudam de preço acima de um tamanho de prompt.
    long_prompt_tokens: int | None = None
    long_input: Decimal | None = None
    long_output: Decimal | None = None


D = Decimal

PRICES: dict[str, Price] = {
    "claude-opus-5-5": Price(D("4"), D("20"), D("0.20")),
    "claude-sonnet-5-5": Price(D("2"), D("10"), D("0.10")),
    "claude-haiku-5-5": Price(
        D("0.10"),
        D("0.50"),
        D("0.01"),
        long_prompt_tokens=100_000,
        long_input=D("0.50"),
        long_output=D("2.50"),
    ),
    "claude-opus-5": Price(D("5"), D("25"), D("0.50")),
    "claude-opus-4-8": Price(D("5"), D("25"), D("0.50")),
    "claude-sonnet-5": Price(D("2"), D("10"), D("0.20")),
}
UNKNOWN_MODEL_PRICE = Price(D("10"), D("50"), D("1"))


def price_for(model: str) -> Price:
    return PRICES.get(model, UNKNOWN_MODEL_PRICE)


def cost_usd(
    model: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> Decimal:
    price = price_for(model)
    input_rate, output_rate = price.input, price.output
    prompt_tokens = input_tokens + cache_read_tokens + cache_write_tokens
    if price.long_prompt_tokens is not None and prompt_tokens > price.long_prompt_tokens:
        input_rate = price.long_input or input_rate
        output_rate = price.long_output or output_rate
    total = (
        input_tokens * input_rate
        + cache_write_tokens * input_rate * CACHE_WRITE_MULTIPLIER
        + cache_read_tokens * price.cache_read
        + output_tokens * output_rate
    )
    return (total / MILLION).quantize(Decimal("0.000001"))
