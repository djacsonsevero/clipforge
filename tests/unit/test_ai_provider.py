"""Adaptador da Anthropic contra um cliente falso: nenhuma chamada sai da máquina."""

import json
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from clipforge_ai import AnthropicProvider, cost_usd
from clipforge_ai import anthropic_provider as module
from clipforge_core.domain.enums import LlmCallStatus
from clipforge_core.domain.llm import LLMPermanentError, LLMRequest, LLMTransientError

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}


def request(model: str = "claude-opus-5-5") -> LLMRequest:
    return LLMRequest(model=model, purpose="teste", system="regras", user="conteúdo", schema=SCHEMA)


def message(
    *,
    text: str = '{"ok": true}',
    stop_reason: str = "end_turn",
    model: str = "claude-opus-5-5",
    stop_details: Any = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        model=model,
        stop_reason=stop_reason,
        stop_details=stop_details,
        content=[
            SimpleNamespace(type="thinking", thinking="..."),
            SimpleNamespace(type="text", text=text),
        ],
        usage=SimpleNamespace(
            input_tokens=1000,
            output_tokens=500,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        ),
        _request_id="req_teste",
    )


class FakeMessages:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def create(self, **params: Any) -> Any:
        self.calls.append(params)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FakeClient:
    def __init__(self, response: Any) -> None:
        self.messages = FakeMessages(response)
        self.beta = SimpleNamespace(messages=FakeMessages(response))


def provider(response: Any) -> tuple[AnthropicProvider, FakeClient]:
    client = FakeClient(response)
    return AnthropicProvider("chave", client=client), client


# Pedido


def test_request_uses_structured_output_effort_and_cached_system() -> None:
    adapter, client = provider(message(model="claude-haiku-5-5"))
    adapter.complete(request("claude-haiku-5-5"))
    params = client.messages.calls[0]
    assert params["output_config"] == {
        "effort": "medium",
        "format": {"type": "json_schema", "schema": SCHEMA},
    }
    assert params["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert params["messages"] == [{"role": "user", "content": "conteúdo"}]
    # O pensamento adaptativo já é o padrão: nada de budget_tokens.
    assert "thinking" not in params
    assert client.beta.messages.calls == []


def test_models_with_server_fallback_use_the_beta() -> None:
    adapter, client = provider(message())
    adapter.complete(request())
    assert client.messages.calls == []
    params = client.beta.messages.calls[0]
    assert params["betas"] == [module.FALLBACK_BETA]
    assert params["fallbacks"] == "default"


# Resposta


def test_successful_response_is_parsed_and_priced() -> None:
    adapter, _ = provider(message())
    response = adapter.complete(request())
    assert response.status is LlmCallStatus.SUCCEEDED
    assert response.data == {"ok": True}
    assert response.input_tokens == 1000
    assert response.output_tokens == 500
    assert response.cost_usd == Decimal("0.014000")
    assert response.extra["request_id"] == "req_teste"


def test_cost_follows_the_model_that_answered() -> None:
    adapter, _ = provider(message(model="claude-haiku-5-5"))
    response = adapter.complete(request())
    assert response.model == "claude-haiku-5-5"
    assert response.cost_usd == cost_usd("claude-haiku-5-5", input_tokens=1000, output_tokens=500)


def test_refusal_keeps_no_data() -> None:
    details = SimpleNamespace(category="cyber")
    adapter, _ = provider(message(text="", stop_reason="refusal", stop_details=details))
    response = adapter.complete(request())
    assert response.status is LlmCallStatus.REFUSED
    assert response.data is None
    assert response.extra["refusal_category"] == "cyber"


def test_truncated_or_invalid_json_is_not_used() -> None:
    adapter, _ = provider(message(text='{"ok": tr', stop_reason="max_tokens"))
    assert adapter.complete(request()).status is LlmCallStatus.TRUNCATED
    adapter, _ = provider(message(text=json.dumps([1, 2])))
    response = adapter.complete(request())
    assert response.status is LlmCallStatus.TRUNCATED
    assert response.data is None


# Erros


def _status_error(kind: type[anthropic.APIStatusError], code: int) -> anthropic.APIStatusError:
    raw = httpx2.Response(code, request=httpx2.Request("POST", "https://api.anthropic.com"))
    return kind("falha com detalhe interno", response=raw, body=None)


@pytest.mark.parametrize(
    ("error", "expected", "message_text"),
    [
        (_status_error(anthropic.AuthenticationError, 401), LLMPermanentError, module.AUTH_MESSAGE),
        (
            _status_error(anthropic.PermissionDeniedError, 403),
            LLMPermanentError,
            module.PERMISSION_MESSAGE,
        ),
        (_status_error(anthropic.NotFoundError, 404), LLMPermanentError, module.NOT_FOUND_MESSAGE),
        (
            _status_error(anthropic.BadRequestError, 400),
            LLMPermanentError,
            module.BAD_REQUEST_MESSAGE,
        ),
        (_status_error(anthropic.RateLimitError, 429), LLMTransientError, module.TRANSIENT_MESSAGE),
        (
            _status_error(anthropic.InternalServerError, 529),
            LLMTransientError,
            module.TRANSIENT_MESSAGE,
        ),
    ],
)
def test_errors_become_safe_messages(
    error: Exception, expected: type[Exception], message_text: str
) -> None:
    adapter, _ = provider(error)
    with pytest.raises(expected) as caught:
        adapter.complete(request())
    assert str(caught.value) == message_text
    assert "detalhe interno" not in str(caught.value)


def test_connection_error_is_transient() -> None:
    error = anthropic.APIConnectionError(
        request=httpx2.Request("POST", "https://api.anthropic.com")
    )
    adapter, _ = provider(error)
    with pytest.raises(LLMTransientError):
        adapter.complete(request())


# Preço


def test_cost_includes_cache_reads_and_writes() -> None:
    cost = cost_usd(
        "claude-opus-5-5",
        input_tokens=1_000_000,
        output_tokens=0,
        cache_read_tokens=1_000_000,
        cache_write_tokens=1_000_000,
    )
    # 4 de entrada, 0,20 de leitura e 4 vezes 1,25 de escrita.
    assert cost == Decimal("9.200000")


def test_long_prompt_tier_changes_the_price() -> None:
    short = cost_usd("claude-haiku-5-5", input_tokens=100_000, output_tokens=1_000_000)
    long = cost_usd("claude-haiku-5-5", input_tokens=100_001, output_tokens=1_000_000)
    assert short == Decimal("0.510000")
    assert long > Decimal("2.5")


def test_unknown_model_is_priced_high() -> None:
    known = cost_usd("claude-opus-5-5", input_tokens=1000, output_tokens=1000)
    unknown = cost_usd("modelo-novo", input_tokens=1000, output_tokens=1000)
    assert unknown > known
