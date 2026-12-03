import re
import uuid
from functools import lru_cache
from pathlib import Path

from app.config import get_settings
from app.storage.base import StorageError

_KEY_PATTERN = re.compile(r"^[0-9a-f\-]{36}/[0-9a-f]{32}\.(pdf|docx|txt|csv)$")


def new_storage_key(org_id: uuid.UUID, file_type: str) -> str:
    """Generated keys only. A user-supplied filename never becomes a path (spec §11)."""
    return f"{org_id}/{uuid.uuid4().hex}.{file_type}"


class LocalStorage:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def _path(self, key: str) -> Path:
        if not _KEY_PATTERN.match(key):
            raise StorageError("Invalid storage key")
        path = (self.root / key).resolve()
        if self.root not in path.parents:  # defence in depth against traversal
            raise StorageError("Storage key escapes the storage root")
        return path

    def put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)  # atomic: readers never see a half-written file

    def get(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise StorageError("Stored file not found")
        return path.read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


@lru_cache
def get_storage() -> LocalStorage:
    return LocalStorage(get_settings().storage_local_path)
