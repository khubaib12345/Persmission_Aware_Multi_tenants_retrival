"""Object storage adapters (local filesystem / MinIO S3-compatible)."""

from __future__ import annotations

import io
import uuid
from pathlib import Path

from app.core.config import get_settings
from app.core.errors import ServiceUnavailable


class StorageBackend:
    name = "base"
    bucket = "local"

    def put(self, key: str, data: bytes, content_type: str) -> str:
        raise NotImplementedError

    def get(self, key: str) -> bytes:
        raise NotImplementedError

    def delete(self, key: str) -> None:
        raise NotImplementedError

    def health(self) -> dict[str, object]:
        raise NotImplementedError


class LocalStorage(StorageBackend):
    name = "local"
    bucket = "local"

    def __init__(self, root: str) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        # Keys are generated server-side; reject anything that escapes the root.
        candidate = (self.root / key).resolve()
        if not str(candidate).startswith(str(self.root)):
            raise ValueError("Storage key escapes the storage root.")
        return candidate

    def put(self, key: str, data: bytes, content_type: str) -> str:
        path = self._resolve(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def get(self, key: str) -> bytes:
        path = self._resolve(key)
        if not path.is_file():
            raise FileNotFoundError(key)
        return path.read_bytes()

    def delete(self, key: str) -> None:
        path = self._resolve(key)
        if path.is_file():
            path.unlink()

    def health(self) -> dict[str, object]:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            probe = self.root / ".healthcheck"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return {"status": "up", "backend": "local", "root": str(self.root)}
        except Exception as exc:
            return {"status": "down", "backend": "local", "error": type(exc).__name__}


class MinioStorage(StorageBackend):
    name = "minio"

    def __init__(self) -> None:
        settings = get_settings()
        from minio import Minio

        if not settings.minio_access_key or not settings.minio_secret_key:
            raise ServiceUnavailable("MinIO credentials are not configured.")
        self.bucket = settings.minio_bucket
        self._client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
        )
        if not self._client.bucket_exists(self.bucket):
            self._client.make_bucket(self.bucket)

    def put(self, key: str, data: bytes, content_type: str) -> str:
        self._client.put_object(
            self.bucket, key, io.BytesIO(data), length=len(data), content_type=content_type
        )
        return key

    def get(self, key: str) -> bytes:
        response = self._client.get_object(self.bucket, key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def delete(self, key: str) -> None:
        self._client.remove_object(self.bucket, key)

    def health(self) -> dict[str, object]:
        try:
            exists = self._client.bucket_exists(self.bucket)
            return {"status": "up" if exists else "degraded", "backend": "minio", "bucket": self.bucket}
        except Exception as exc:
            return {"status": "down", "backend": "minio", "error": type(exc).__name__}


_backend: StorageBackend | None = None


def get_storage() -> StorageBackend:
    global _backend
    if _backend is None:
        settings = get_settings()
        if settings.storage_backend == "minio":
            _backend = MinioStorage()
        else:
            _backend = LocalStorage(settings.storage_local_root)
    return _backend


def build_object_key(*, tenant_id: uuid.UUID, document_id: uuid.UUID, version: int, filename: str) -> str:
    safe = filename.replace("/", "_").replace("\\", "_")
    return f"tenant/{tenant_id}/documents/{document_id}/v{version}/{safe}"
