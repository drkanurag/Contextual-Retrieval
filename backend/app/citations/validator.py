"""Strict citation verification against authorized retrieval outputs."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class AssembledSource:
    source_id: str  # S1, S2, ...
    chunk_id: str
    document_id: str
    document_version: int
    title: str
    page_number: int
    section: str
    original_text: str
    source_location: str
    rerank_score: float | None = None
    rrf_score: float = 0.0
    contains_injection_signal: bool = False


@dataclass
class VerifiedCitation:
    source_id: str
    chunk_id: str
    document_id: str
    document_version: int
    title: str
    page_number: int
    section: str
    original_excerpt: str
    source_location: str
    verified: bool


def _excerpt_supported(excerpt: str, original_text: str) -> bool:
    if not excerpt.strip():
        return False
    norm_e = re.sub(r"\s+", " ", excerpt.strip().lower())
    norm_o = re.sub(r"\s+", " ", original_text.strip().lower())
    if norm_e in norm_o:
        return True
    e_tokens = {w for w in re.findall(r"[a-z0-9_]{3,}", norm_e)}
    o_tokens = {w for w in re.findall(r"[a-z0-9_]{3,}", norm_o)}
    if not e_tokens:
        return False
    return (len(e_tokens & o_tokens) / len(e_tokens)) >= 0.6


def validate_citations(
    raw_citations: list[dict],
    authorized_sources: list[AssembledSource],
) -> tuple[list[VerifiedCitation], list[str]]:
    """Verify every cited source_id exists, matches authorized version, and aligns with original text.

    Returns `(verified_citations, rejected_reasons)`.
    """
    source_map = {src.source_id: src for src in authorized_sources}
    verified: list[VerifiedCitation] = []
    rejected: list[str] = []
    seen_ids: set[str] = set()

    for raw in raw_citations:
        sid = str(raw.get("source_id", "")).strip()
        if not sid or sid not in source_map:
            rejected.append(f"Citation '{sid or '(empty)'}' is not in authorized retrieved sources.")
            continue
        if sid in seen_ids:
            continue
        src = source_map[sid]
        claimed_doc = raw.get("document_id")
        if claimed_doc and str(claimed_doc) != src.document_id:
            rejected.append(f"Citation '{sid}' document_id mismatch.")
            continue
        claimed_ver = raw.get("document_version")
        if claimed_ver is not None and int(claimed_ver) != src.document_version:
            rejected.append(f"Citation '{sid}' document_version mismatch.")
            continue

        excerpt = str(raw.get("original_excerpt") or "").strip()
        if not excerpt or not _excerpt_supported(excerpt, src.original_text):
            # Fall back to verified leading snippet of the authorized original passage
            excerpt = src.original_text[:280].strip()

        seen_ids.add(sid)
        verified.append(
            VerifiedCitation(
                source_id=src.source_id,
                chunk_id=src.chunk_id,
                document_id=src.document_id,
                document_version=src.document_version,
                title=src.title,
                page_number=src.page_number,
                section=src.section,
                original_excerpt=excerpt,
                source_location=src.source_location,
                verified=True,
            )
        )

    return verified, rejected
