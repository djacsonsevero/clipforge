"""Regras de aquisição de arquivos (docs/adr/0004-aquisicao-de-arquivos.md)."""

import ipaddress
from urllib.parse import urlsplit

# A política do YouTube proíbe baixar sem aprovação escrita, mesmo com licença ou aval do titular.
BLOCKED_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com", "googlevideo.com", "ytimg.com")
UPLOAD_EXTENSIONS = frozenset(
    {"mp4", "mov", "m4v", "mkv", "webm", "avi", "mp3", "wav", "m4a", "flac", "ogg", "aac"}
)


class UrlNotAllowedError(ValueError):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def check_direct_url(url: str) -> str:
    """Recusa o que nunca é válido. Devolve o host, para o chamador conferir o IP resolvido."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme not in {"http", "https"} or not host:
        raise UrlNotAllowedError("Informe um link http ou https.")
    # Credenciais na URL indicariam acesso restrito: o sistema não contorna bloqueios.
    if parts.username or parts.password:
        raise UrlNotAllowedError("O link não pode conter usuário ou senha.")
    if any(host == item or host.endswith(f".{item}") for item in BLOCKED_HOSTS):
        raise UrlNotAllowedError(
            "O YouTube não permite baixar vídeos. Envie o arquivo recebido do titular."
        )
    return host


def is_public_address(address: str) -> bool:
    """Impede usar o worker para alcançar a rede interna, como o banco ou o Redis."""
    parsed = ipaddress.ip_address(address)
    mapped = getattr(parsed, "ipv4_mapped", None)
    return (mapped or parsed).is_global


def extension_of(filename: str) -> str | None:
    if "." not in filename:
        return None
    extension = filename.rsplit(".", 1)[1].lower()
    return extension if extension in UPLOAD_EXTENSIONS else None
