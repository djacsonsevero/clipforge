"""Download por link direto, com as proteções de um worker que alcança a rede interna."""

import hashlib
import socket
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urljoin

import httpx2

from clipforge_core.domain.acquisition import (
    UrlNotAllowedError,
    check_direct_url,
    is_public_address,
)
from clipforge_core.domain.catalog import CatalogPermanentError, CatalogTransientError

MAX_REDIRECTS = 5
CHUNK_BYTES = 1024 * 1024
TIMEOUT = httpx2.Timeout(30, read=120)


def _resolve(host: str) -> list[str]:
    try:
        return [str(item[4][0]) for item in socket.getaddrinfo(host, None)]
    except OSError as exc:
        raise CatalogTransientError("Não foi possível resolver o endereço do link.") from exc


def assert_allowed(url: str) -> None:
    """Confere cada salto, para um redirecionamento não levar à rede interna ou ao YouTube.

    Um DNS que mude de resposta entre esta consulta e a conexão ainda poderia escapar; o risco é
    limitado porque só administradores informam links.
    """
    try:
        host = check_direct_url(url)
    except UrlNotAllowedError as exc:
        raise CatalogPermanentError(exc.message) from exc
    addresses = _resolve(host)
    if not addresses or not all(is_public_address(item) for item in addresses):
        raise CatalogPermanentError("O link não aponta para um endereço público.")


def download(
    url: str,
    target: Path,
    *,
    max_bytes: int,
    transport: httpx2.BaseTransport | None = None,
    on_progress: Callable[[float], None] | None = None,
) -> tuple[str, int]:
    """Grava em `target` e devolve o SHA-256 e o tamanho. Remove o arquivo se falhar."""
    digest = hashlib.sha256()
    size = 0
    try:
        with httpx2.Client(timeout=TIMEOUT, transport=transport) as client:
            current = url
            for _ in range(MAX_REDIRECTS + 1):
                assert_allowed(current)
                with client.stream("GET", current) as response:
                    if response.is_redirect:
                        location = response.headers.get("location", "")
                        current = urljoin(current, location)
                        continue
                    _check_status(response)
                    declared = response.headers.get("content-length", "")
                    expected = int(declared) if declared.isdigit() else 0
                    with target.open("wb") as handle:
                        for chunk in response.iter_bytes(CHUNK_BYTES):
                            size += len(chunk)
                            if size > max_bytes:
                                raise CatalogPermanentError(
                                    "O arquivo excede o tamanho máximo permitido."
                                )
                            digest.update(chunk)
                            handle.write(chunk)
                            if on_progress is not None and expected > 0:
                                on_progress(min(size / expected, 1.0))
                    return digest.hexdigest(), size
            raise CatalogPermanentError("O link tem redirecionamentos demais.")
    except httpx2.TransportError as exc:
        target.unlink(missing_ok=True)
        raise CatalogTransientError("Falha de rede ao baixar o arquivo.") from exc
    except Exception:
        target.unlink(missing_ok=True)
        raise


def _check_status(response: httpx2.Response) -> None:
    if response.is_success:
        return
    if response.status_code == 429 or response.is_server_error:
        raise CatalogTransientError(f"O servidor do link respondeu HTTP {response.status_code}.")
    # 401, 402, 403 e parecidos: o sistema não tenta contornar paywall ou bloqueio.
    raise CatalogPermanentError(f"O servidor recusou o download (HTTP {response.status_code}).")
