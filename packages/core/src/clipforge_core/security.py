"""Cifra dos tokens do YouTube e assinatura do estado do OAuth (docs/adr/0016).

O token de renovação dá acesso ao canal: no banco, ele só existe cifrado. A chave fica no `.env`
e nunca no banco, de modo que um vazamento do banco sozinho não entrega os canais.
"""

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from clipforge_core.config import get_settings

STATE_MAX_AGE_SECONDS = 600


class SecretsNotConfiguredError(RuntimeError):
    pass


class InvalidStateError(ValueError):
    pass


def _key() -> bytes:
    key = get_settings().token_encryption_key
    if key is None:
        raise SecretsNotConfiguredError("Defina TOKEN_ENCRYPTION_KEY no .env.")
    return key.get_secret_value().encode()


def encrypt(value: str) -> str:
    return Fernet(_key()).encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return Fernet(_key()).decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise SecretsNotConfiguredError(
            "Não foi possível decifrar o token: a TOKEN_ENCRYPTION_KEY mudou?"
        ) from exc


def _sign(payload: bytes) -> str:
    digest = hmac.new(hashlib.sha256(_key()).digest(), payload, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def sign_state(data: dict[str, Any], *, now: float | None = None) -> str:
    """Estado do OAuth assinado e com validade: impede que outra pessoa conclua a conexão."""
    body = {
        **data,
        "exp": int((now or time.time()) + STATE_MAX_AGE_SECONDS),
        "n": secrets.token_hex(8),
    }
    payload = (
        base64.urlsafe_b64encode(json.dumps(body, sort_keys=True).encode()).decode().rstrip("=")
    )
    return f"{payload}.{_sign(payload.encode())}"


def read_state(state: str, *, now: float | None = None) -> dict[str, Any]:
    payload, _, signature = state.partition(".")
    if not payload or not hmac.compare_digest(signature, _sign(payload.encode())):
        raise InvalidStateError("Estado do OAuth inválido.")
    padded = payload + "=" * (-len(payload) % 4)
    data: dict[str, Any] = json.loads(base64.urlsafe_b64decode(padded))
    if int(data.get("exp", 0)) < (now or time.time()):
        raise InvalidStateError("A conexão expirou. Tente de novo.")
    return data
