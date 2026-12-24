"""Strict exact-excerpt citation verification against authorized retrieval outputs."""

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
    identity_valid: bool
    excerpt_valid: bool
    claim_support_score: float
    verified: bool


def normalize_excerpt(value: str) -> str:
    """Normalize whitespace and case for deterministic exact-substring citation matching."""
    return re.sub(r"\s+", " ", value.strip()).casefold()


def excerpt_supported(excerpt: str, source: str) -> bool:
    """Return True only if the normalized excerpt appears verbatim inside the source text."""
    normalized = normalize_excerpt(excerpt)
    return bool(normalized) and (normalized in normalize_excerpt(source))


def compute_claim_support(claim: str, source: str) -> float:
    """Measure lexical content-term grounding of a sentence against a source passage."""
    c_toks = {w for w in re.findall(r"[a-z0-9_.\-]{3,}", claim.casefold())}
    s_toks = {w for w in re.findall(r"[a-z0-9_.\-]{3,}", source.casefold())}
    if not c_toks:
        return 0.0
    return round(len(c_toks & s_toks) / len(c_toks), 4)


def validate_citations(
    raw_citations: list[dict],
    authorized_sources: list[AssembledSource],
) -> tuple[list[VerifiedCitation], list[str]]:
    """Strictly verify every citation's source identity, version, and verbatim excerpt.

    Never converts an invalid or missing excerpt into a verified citation by
    silently substituting unrelated source text.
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
        if not excerpt_supported(excerpt, src.original_text):
            rejected.append(f"Citation '{sid}' excerpt is not an exact substring of the authorized source.")
            continue

        seen_ids.add(sid)
        support = compute_claim_support(excerpt, src.original_text)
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
                identity_valid=True,
                excerpt_valid=True,
                claim_support_score=support,
                verified=True,
            )
        )

    return verified, rejected
