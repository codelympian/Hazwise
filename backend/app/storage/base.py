"""StorageBackend interface (spec §3: local filesystem now, S3 later)."""

from typing import Protocol


class StorageError(RuntimeError):
    pass


class StorageBackend(Protocol):
    def put(self, key: str, data: bytes) -> None: ...

    def get(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...
