"""Armazenamento de arquivos. Nesta versão, disco local; S3 entra atrás da mesma interface."""

import hashlib
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]*(/[a-z0-9][a-z0-9._-]*)*$")
HASH_CHUNK_BYTES = 1024 * 1024


class InvalidKeyError(ValueError):
    pass


@dataclass(frozen=True)
class DiskSpace:
    total_bytes: int
    free_bytes: int


class Storage(Protocol):
    def path_for(self, key: str) -> Path: ...

    def delete(self, key: str) -> None: ...

    def disk_space(self) -> DiskSpace: ...


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self._root = root

    def path_for(self, key: str) -> Path:
        """O padrão da chave já impede `..` e caminhos absolutos; a segunda checagem é reserva."""
        if not KEY_PATTERN.fullmatch(key) or ".." in key:
            raise InvalidKeyError(key)
        path = (self._root / key).resolve()
        if not path.is_relative_to(self._root.resolve()):
            raise InvalidKeyError(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def delete(self, key: str) -> None:
        self.path_for(key).unlink(missing_ok=True)

    def disk_space(self) -> DiskSpace:
        usage = shutil.disk_usage(self._root)
        return DiskSpace(total_bytes=usage.total, free_bytes=usage.free)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()
