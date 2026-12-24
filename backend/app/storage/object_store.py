"""Object storage abstraction supporting local filesystem and S3-compatible backends."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Protocol

from app.config.settings import Settings, get_settings
from app.core.exceptions import NotFoundError, ValidationAppError


class ObjectStorage(Protocol):
    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> bool: ...
    def exists(self, key: str) -> bool: ...


class LocalFileStorage:
    """Safe path-jailed local filesystem object storage."""

    def __init__(self, base_path: str) -> None:
        self.base_path = Path(base_path).resolve()
        self.base_path.mkdir(parents=True, exist_ok=True)

    def _resolve(self, key: str) -> Path:
        normalized = key.lstrip("/").replace("\\", "/")
        if ".." in normalized.split("/"):
            raise ValidationAppError("Invalid object storage key.", code="invalid_storage_key")
        target = (self.base_path / normalized).resolve()
        if self.base_path not in target.parents and target != self.base_path:
            raise ValidationAppError("Storage path traversal blocked.", code="invalid_storage_key")
        return target

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        target = self._resolve(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)
        return key

    def get(self, key: str) -> bytes:
        target = self._resolve(key)
        if not target.exists():
            raise NotFoundError(f"Stored object not found: {key}")
        return target.read_bytes()

    def delete(self, key: str) -> bool:
        target = self._resolve(key)
        if not target.exists():
            return False
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        return True

    def exists(self, key: str) -> bool:
        return self._resolve(key).exists()


class S3ObjectStorage:
    """S3-compatible (MinIO / AWS S3) adapter using boto3 when installed."""

    def __init__(self, settings: Settings) -> None:
        import boto3  # type: ignore[import-untyped]

        self.bucket = settings.s3_bucket_name
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint_url or None,
            aws_access_key_id=settings.s3_access_key or None,
            aws_secret_access_key=settings.s3_secret_key or None,
            region_name=settings.s3_region,
        )

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        return key

    def get(self, key: str) -> bytes:
        resp = self.client.get_object(Bucket=self.bucket, Key=key)
        return bytes(resp["Body"].read())

    def delete(self, key: str) -> bool:
        self.client.delete_object(Bucket=self.bucket, Key=key)
        return True

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False


_storage_instance: ObjectStorage | None = None


def get_object_storage(settings: Settings | None = None) -> ObjectStorage:
    global _storage_instance
    if _storage_instance is not None:
        return _storage_instance
    cfg = settings or get_settings()
    if cfg.storage_backend == "s3":
        _storage_instance = S3ObjectStorage(cfg)
    else:
        _storage_instance = LocalFileStorage(cfg.storage_local_path)
    return _storage_instance


def reset_object_storage() -> None:
    global _storage_instance
    _storage_instance = None
