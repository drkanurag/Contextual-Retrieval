"""Configurable regex-based PII detection and redaction."""

from __future__ import annotations

import re

_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("PHONE", re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}\b")),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("API_KEY", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,})\b")),
]


def detect_pii(text: str) -> dict[str, int]:
    """Return counts of detected PII categories without exposing raw values."""
    counts: dict[str, int] = {}
    for label, pattern in _PII_PATTERNS:
        found = len(pattern.findall(text))
        if found:
            counts[label] = found
    return counts


def redact_pii(text: str) -> tuple[str, dict[str, int]]:
    """Redact configured PII patterns and return redacted text + counts."""
    counts: dict[str, int] = {}
    redacted = text
    for label, pattern in _PII_PATTERNS:
        redacted, n = pattern.subn(f"[REDACTED_{label}]", redacted)
        if n:
            counts[label] = n
    return redacted, counts
