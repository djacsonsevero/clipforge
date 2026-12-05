"""Adaptador da API da Anthropic com saída estruturada (docs/adr/0009).

- O JSON vem por `output_config.format`, que garante um texto válido contra o schema.
- O pensamento adaptativo é o padrão dos modelos atuais; a profundidade é o `effort`.
- As instruções estáveis vão no `system` com `cache_control`, para pedidos do mesmo vídeo
  aproveitarem o cache quando o prefixo passa do tamanho mínimo.
- Nos modelos que aceitam, uma recusa é refeita pelo próprio servidor em outro modelo
  (`fallbacks: "default"`); o custo é calculado pelo modelo que de fato respondeu.
- O SDK já repete erros de rede e de limite de taxa; o que sobrar vira erro transitório e o job
  tenta de novo mais tarde.
"""

import json
from typing import Any

import anthropic

from clipforge_ai.pricing import cost_usd
from clipforge_core.domain.enums import LlmCallStatus
from clipforge_core.domain.llm import (
    LLMPermanentError,
    LLMRequest,
    LLMResponse,
    LLMTransientError,
)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Modelos com reserva de recusa no servidor. A Haiku 5.5 não tem.
FALLBACK_MODELS = frozenset(
    {
        "claude-opus-5-5",
        "claude-opus-5",
        "claude-sonnet-5-5",
        "claude-fable-5-2",
        "claude-fable-5-1",
    }
)
TIMEOUT_SECONDS = 300.0
MAX_RETRIES = 3

# Só estes textos chegam ao painel: a resposta do fornecedor fica no log.
AUTH_MESSAGE = "A Anthropic recusou a chave da API. Confira ANTHROPIC_API_KEY."
PERMISSION_MESSAGE = "A chave da API não tem acesso a este modelo."
NOT_FOUND_MESSAGE = "Modelo de IA não encontrado. Confira LLM_MODEL e LLM_MODEL_CHEAP."
BAD_REQUEST_MESSAGE = "A Anthropic recusou o pedido como inválido."
TRANSIENT_MESSAGE = "A API da Anthropic está indisponível no momento."


def _usage(response: Any) -> dict[str, int]:
    usage = response.usage
    return {
        "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
        "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
        "cache_read_tokens": int(getattr(usage, "cache_read_input_tokens", 0) or 0),
        "cache_write_tokens": int(getattr(usage, "cache_creation_input_tokens", 0) or 0),
    }


def _text_of(response: Any) -> str:
    return "".join(block.text for block in response.content if block.type == "text")


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str, *, client: Any | None = None) -> None:
        self._client = client or anthropic.Anthropic(
            api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=MAX_RETRIES
        )

    def _send(self, request: LLMRequest) -> Any:
        params: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "system": [
                {"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}
            ],
            "messages": [{"role": "user", "content": request.user}],
            "output_config": {
                "effort": request.effort,
                "format": {"type": "json_schema", "schema": request.schema},
            },
        }
        if request.model in FALLBACK_MODELS:
            return self._client.beta.messages.create(
                betas=[FALLBACK_BETA], fallbacks="default", **params
            )
        return self._client.messages.create(**params)

    def complete(self, request: LLMRequest) -> LLMResponse:
        try:
            response = self._send(request)
        except anthropic.AuthenticationError as exc:
            raise LLMPermanentError(AUTH_MESSAGE) from exc
        except anthropic.PermissionDeniedError as exc:
            raise LLMPermanentError(PERMISSION_MESSAGE) from exc
        except anthropic.NotFoundError as exc:
            raise LLMPermanentError(NOT_FOUND_MESSAGE) from exc
        except anthropic.BadRequestError as exc:
            raise LLMPermanentError(BAD_REQUEST_MESSAGE) from exc
        except anthropic.RateLimitError as exc:
            raise LLMTransientError(TRANSIENT_MESSAGE) from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                raise LLMTransientError(TRANSIENT_MESSAGE) from exc
            raise LLMPermanentError(BAD_REQUEST_MESSAGE) from exc
        except anthropic.APIConnectionError as exc:
            raise LLMTransientError(TRANSIENT_MESSAGE) from exc
        return self._to_response(response)

    def _to_response(self, response: Any) -> LLMResponse:
        usage = _usage(response)
        model = str(getattr(response, "model", "") or "")
        data: dict[str, Any] | None = None
        if response.stop_reason == "refusal":
            status = LlmCallStatus.REFUSED
        elif response.stop_reason == "max_tokens":
            status = LlmCallStatus.TRUNCATED
        else:
            try:
                parsed = json.loads(_text_of(response))
            except json.JSONDecodeError:
                parsed = None
            status = (
                LlmCallStatus.SUCCEEDED if isinstance(parsed, dict) else LlmCallStatus.TRUNCATED
            )
            data = parsed if isinstance(parsed, dict) else None
        details = getattr(response, "stop_details", None)
        return LLMResponse(
            provider=self.name,
            model=model,
            status=status,
            data=data,
            cost_usd=cost_usd(model, **usage),
            extra={
                "request_id": getattr(response, "_request_id", None),
                "refusal_category": getattr(details, "category", None) if details else None,
            },
            **usage,
        )
