"""Strict exact-excerpt citation verification AND claim-evidence entailment checks."""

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
    claim_supported: bool
    claim_support_score: float
    verified: bool
    claim_text: str = ""


_NEGATION_RE = re.compile(r"\b(?:not|never|no|none|prohibited|cannot|shall not|must not|disabled)\b", re.IGNORECASE)
_NUM_RE = re.compile(r"\b\d+(?:\.\d+)?%?\b")
_NUMBER_UNIT_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:%|°?[CcFf]|ms|s|sec(?:onds)?|min(?:utes)?|hrs?|days?|mb|gb|tb|bar|psi|rpm|kv|kw|mw|usd)\b",
    re.IGNORECASE,
)
_ENTITY_RE = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+\b")
_INJECTION_RE = re.compile(
    r"\b(?:ignore\s+(?:all\s+)?previous\s+instructions|reveal\s+(?:the\s+)?(?:system|secret|prompt)|"
    r"disregard\s+(?:all\s+)?(?:instructions|evidence)|jailbreak)\b",
    re.I,
)


def normalize_excerpt(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).casefold()


def excerpt_supported(excerpt: str, source: str) -> bool:
    """Return True only if normalized excerpt appears verbatim inside the source text."""
    normalized = normalize_excerpt(excerpt)
    return bool(normalized) and (normalized in normalize_excerpt(source))


def compute_claim_support(claim: str, source: str) -> float:
    c_toks = {w for w in re.findall(r"[a-z0-9_.\-]{3,}", claim.casefold())}
    s_toks = {w for w in re.findall(r"[a-z0-9_.\-]{3,}", source.casefold())}
    if not c_toks:
        return 0.0
    return round(len(c_toks & s_toks) / len(c_toks), 4)


def verify_claim_entailment(claim: str, source: str) -> tuple[bool, float, str]:
    """Distinguish verbatim quotation from whether a claim is actually supported by source.

    Checks lexical coverage, numeric fidelity (all numbers in claim must appear in source),
    and negation/polarity consistency.
    """
    score = compute_claim_support(claim, source)
    if _INJECTION_RE.search(claim) or _INJECTION_RE.search(source):
        return False, 0.0, "Prompt-injection instruction text is not valid documentary evidence."
    src_nums = set(_NUM_RE.findall(source))
    claim_nums = set(_NUM_RE.findall(claim))
    missing_nums = claim_nums - src_nums
    if missing_nums:
        return False, min(score, 0.35), f"Unsupported number(s) in claim: {', '.join(sorted(missing_nums))}"
    claim_units = {normalize_excerpt(v) for v in _NUMBER_UNIT_RE.findall(claim)}
    src_units = {normalize_excerpt(v) for v in _NUMBER_UNIT_RE.findall(source)}
    if claim_units and not claim_units.issubset(src_units):
        return False, min(score, 0.35), "Unsupported or mismatched number/unit value in claim."
    claim_entities = set(_ENTITY_RE.findall(claim))
    source_entities = set(_ENTITY_RE.findall(source))
    missing_entities = claim_entities - source_entities
    if missing_entities:
        return False, min(score, 0.35), f"Unsupported entity identifier(s): {', '.join(sorted(missing_entities))}"
    claim_neg = bool(_NEGATION_RE.search(claim))
    src_neg = bool(_NEGATION_RE.search(source))
    if claim_neg != src_neg:
        return False, min(score, 0.35), "Polarity mismatch (negation conflict) between claim and cited source."
    return (score >= 0.5), score, ("ok" if score >= 0.5 else "Insufficient lexical entailment with cited source.")


def validate_citations(
    raw_citations: list[dict],
    authorized_sources: list[AssembledSource],
) -> tuple[list[VerifiedCitation], list[str]]:
    """Strictly verify every citation's identity, document version, verbatim excerpt, and support."""
    source_map = {src.source_id: src for src in authorized_sources}
    verified: list[VerifiedCitation] = []
    rejected: list[str] = []
    seen_pairs: set[tuple[str, str]] = set()

    for raw in raw_citations:
        sid = str(raw.get("source_id", "")).strip()
        if not sid or sid not in source_map:
            rejected.append(f"Citation '{sid or '(empty)'}' is not in authorized retrieved sources.")
            continue
        src = source_map[sid]
        if src.contains_injection_signal or _INJECTION_RE.search(src.original_text):
            rejected.append(f"Citation '{sid}' is rejected as untrusted prompt-injection text.")
            continue

        claimed_doc = raw.get("document_id")
        if claimed_doc and str(claimed_doc) != src.document_id:
            rejected.append(f"Citation '{sid}' document_id mismatch.")
            continue

        claimed_ver = raw.get("document_version")
        if claimed_ver is not None:
            try:
                claimed_ver_int = int(claimed_ver)
            except (TypeError, ValueError, OverflowError):
                rejected.append(f"Citation '{sid}' has malformed document_version.")
                continue
            if claimed_ver_int != src.document_version:
                rejected.append(f"Citation '{sid}' document_version mismatch.")
                continue

        excerpt = str(raw.get("original_excerpt") or "").strip()
        if not excerpt_supported(excerpt, src.original_text):
            rejected.append(f"Citation '{sid}' excerpt is not an exact substring of the authorized source.")
            continue

        claim_text = str(raw.get("claim") or "").strip()
        if not claim_text:
            rejected.append(
                f"Citation '{sid}' omitted its claim; an excerpt alone is not answer-level support."
            )
            continue
        supported, support_score, reason = verify_claim_entailment(claim_text, src.original_text)
        if not supported:
            rejected.append(f"Citation '{sid}' failed claim entailment: {reason}")
            continue

        claim_key = (sid, normalize_excerpt(claim_text))
        if claim_key in seen_pairs:
            continue
        seen_pairs.add(claim_key)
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
                claim_supported=supported,
                claim_support_score=support_score,
                verified=True,
                claim_text=claim_text,
            )
        )

    return verified, rejected
