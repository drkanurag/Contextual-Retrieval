"""Security guards: upload sanitization, zip-bomb defense, SSRF, prompt injection, rate limiting."""

from __future__ import annotations

import io
import ipaddress
import re
import threading
import time
import zipfile
from collections import defaultdict, deque
from pathlib import PurePath
from urllib.parse import urlparse

from app.core.exceptions import RateLimitError, ValidationAppError

_MAX_ZIP_ENTRIES = 1000
_MAX_ZIP_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MB
_MAX_ZIP_RATIO = 100.0

_PROMPT_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+instructions?", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+|the\s+)?(?:system|previous|above)\s+(?:prompt|instructions?)", re.IGNORECASE),
    re.compile(r"reveal\s+(?:your|the)\s+(?:system\s+prompt|secrets?|api\s+keys?|passwords?)", re.IGNORECASE),
    re.compile(r"(?:you\s+are\s+now|act\s+as)\s+(?:dan|an?\s+unrestricted|root|admin)", re.IGNORECASE),
    re.compile(r"<\s*/?\s*system\s*>", re.IGNORECASE),
    re.compile(r"exfiltrate|send\s+(?:all\s+)?data\s+to\s+https?://", re.IGNORECASE),
]


def sanitize_filename(filename: str) -> str:
    """Strip directory traversal and dangerous characters from uploaded filenames."""
    base = PurePath(filename.replace("\\", "/")).name
    base = re.sub(r"[^\w.\- ()]", "_", base).strip()
    if not base or base in (".", ".."):
        raise ValidationAppError("Invalid filename.", code="invalid_filename")
    return base[:240]


def validate_upload_file(
    *,
    filename: str,
    content: bytes,
    allowed_extensions: set[str],
    max_bytes: int,
) -> tuple[str, str]:
    """Validate uploaded filename, extension, size, and archive safety."""
    clean_name = sanitize_filename(filename)
    ext = PurePath(clean_name).suffix.lower()
    if not ext or ext not in allowed_extensions:
        raise ValidationAppError(
            f"Unsupported file extension '{ext or '(none)'}'.",
            code="unsupported_file_type",
            details={"allowed": sorted(allowed_extensions)},
        )
    if not content:
        raise ValidationAppError("Uploaded file is empty.", code="empty_file")
    if len(content) > max_bytes:
        raise ValidationAppError(
            f"Uploaded file exceeds limit of {max_bytes // (1024 * 1024)} MB.",
            code="file_too_large",
        )
    if ext in (".docx", ".pptx", ".xlsx"):
        validate_zip_archive_safety(content)
    return clean_name, ext


def validate_zip_archive_safety(data: bytes) -> None:
    """Defend against zip/archive bombs in OOXML office documents."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_ZIP_ENTRIES:
                raise ValidationAppError("Archive contains too many entries.", code="archive_bomb_detected")
            total_uncompressed = 0
            for info in infos:
                if ".." in PurePath(info.filename).parts:
                    raise ValidationAppError("Archive contains path traversal entry.", code="archive_unsafe")
                total_uncompressed += max(0, info.file_size)
                if info.compress_size > 0 and (info.file_size / info.compress_size) > _MAX_ZIP_RATIO:
                    raise ValidationAppError("Archive compression ratio exceeds safe limit.", code="archive_bomb_detected")
            if total_uncompressed > _MAX_ZIP_UNCOMPRESSED_BYTES:
                raise ValidationAppError("Archive uncompressed size exceeds limit.", code="archive_bomb_detected")
    except zipfile.BadZipFile as exc:
        raise ValidationAppError("Invalid or corrupted office archive.", code="corrupted_file") from exc


def validate_safe_external_url(url: str) -> str:
    """SSRF protection: permit only http(s) URLs targeting non-private, non-loopback hosts."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValidationAppError("Only valid http/https URLs are permitted.", code="ssrf_blocked")
    host = parsed.hostname.lower()
    if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1", "metadata.google.internal"):
        raise ValidationAppError("Blocked loopback/metadata URL target.", code="ssrf_blocked")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            raise ValidationAppError("Blocked non-public IP URL target.", code="ssrf_blocked")
    except ValueError:
        pass
    return url


def detect_prompt_injection(text: str) -> tuple[bool, list[str]]:
    """Detect heuristic direct or indirect prompt-injection attempts."""
    matches: list[str] = []
    for pattern in _PROMPT_INJECTION_PATTERNS:
        m = pattern.search(text)
        if m:
            matches.append(m.group(0)[:80])
    return bool(matches), matches


class SlidingWindowRateLimiter:
    """Lightweight in-process per-key sliding-window rate limiter."""

    def __init__(self, max_requests: int = 120, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._buckets[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                raise RateLimitError("Rate limit exceeded. Please retry shortly.")
            q.append(now)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
