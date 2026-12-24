"""Deterministic hashing and identifier utilities."""

from __future__ import annotations

import hashlib
import json
import uuid


def new_id() -> str:
    """Generate a compact UUID4 string identifier."""
    return str(uuid.uuid4())


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def create_chunk_id(
    document_id: str,
    document_version: int,
    chunk_position: int,
    original_text: str,
) -> str:
    """Create deterministic structured SHA-256 identity for a document chunk.

    Matches the reference specification: JSON array with compact separators,
    `ensure_ascii=False`, UTF-8 encoded, SHA-256 hex digest.
    """
    if not document_id or not isinstance(document_id, str):
        raise ValueError("document_id must be a non-empty string")
    if isinstance(document_version, bool) or not isinstance(document_version, int) or document_version < 1:
        raise ValueError("document_version must be a positive integer")
    if isinstance(chunk_position, bool) or not isinstance(chunk_position, int) or chunk_position < 0:
        raise ValueError("chunk_position must be a non-negative integer")
    if not isinstance(original_text, str):
        raise ValueError("original_text must be a string")

    payload = json.dumps(
        [
            document_id,
            document_version,
            chunk_position,
            original_text,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_cache_key(
    *,
    namespace: str,
    tenant_id: str,
    permission_version: int,
    index_version: str,
    prompt_version: str = "",
    payload: object = "",
) -> str:
    """Construct authorization-, version-, and config-scoped cache key."""
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    digest = sha256_text(serialized)[:24]
    return (
        f"{namespace}:t:{tenant_id}:pv:{permission_version}"
        f":iv:{index_version}:prv:{prompt_version or 'none'}:h:{digest}"
    )
