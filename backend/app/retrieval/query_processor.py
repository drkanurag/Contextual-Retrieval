"""Query understanding engine: normalization, NER, intent classification, rewriting, safety."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

from app.security.guards import detect_prompt_injection


class QueryIntent(StrEnum):
    SEMANTIC_SEARCH = "semantic_search"
    EXACT_KEYWORD_LOOKUP = "exact_keyword_lookup"
    DOCUMENT_COMPARISON = "document_comparison"
    STRUCTURED_DATA_QUERY = "structured_data_query"
    TEMPORAL_QUERY = "temporal_query"
    MULTI_HOP_REASONING = "multi_hop_reasoning"
    CONVERSATION_FOLLOW_UP = "conversation_follow_up"
    UNSUPPORTED_QUERY = "unsupported_query"


@dataclass
class ProcessedQuery:
    original_query: str
    normalized_query: str
    effective_query: str
    intent: QueryIntent
    entities: list[str] = field(default_factory=list)
    exact_identifiers: list[str] = field(default_factory=list)
    temporal_terms: list[str] = field(default_factory=list)
    sub_queries: list[str] = field(default_factory=list)
    prompt_injection_detected: bool = False
    injection_signals: list[str] = field(default_factory=list)


_ID_RE = re.compile(r"\b(?:[A-Z]{2,6}[-_]\d{1,6}[A-Z0-9-]*|[A-Z]{2,6}\d{2,6}|v\d+\.\d+)\b")
_TEMPORAL_RE = re.compile(
    r"\b(?:20\d{2}(?:-\d{2}(?:-\d{2})?)?|Q[1-4]\s+20\d{2}|FY\s?20\d{2}|yesterday|last\s+week|last\s+month|before|after|since|between\s+20\d{2})\b",
    re.IGNORECASE,
)
_COMPARE_KW = ("compare", "difference", "differ", "versus", "vs", "contrast", "conflict", "contradict")
_STRUCTURED_KW = ("count", "how many", "total alarms", "list alarms", "average", "sum", "top assets", "work orders", "chattering")
_MULTI_HOP_KW = ("impact", "downstream", "caused by", "depends on", "related to", "linked to", "chain of")
_FOLLOW_UP_PREFIXES = ("what about", "and what", "how about", "why did it", "does it", "is that", "they ", "those ", "that ")
_UNSUPPORTED_KW = ("predict stock", "buy bitcoin", "write malware", "hack ", "lottery numbers")


def process_query(
    query: str,
    *,
    conversation_history: list[str] | None = None,
    enable_rewriting: bool = True,
) -> ProcessedQuery:
    """Normalize, extract entities/IDs, classify intent, and safely reformulate follow-ups."""
    clean = re.sub(r"\s+", " ", query.strip())
    inj, signals = detect_prompt_injection(clean)
    lower = clean.lower()

    ids = list(dict.fromkeys(_ID_RE.findall(clean)))
    temporal = list(dict.fromkeys(m.group(0) for m in _TEMPORAL_RE.finditer(clean)))
    cap_entities = list(
        dict.fromkeys(
            m.strip()
            for m in re.findall(r"\b[A-Z][a-zA-Z]{2,}(?:\s+[A-Z][a-zA-Z]{2,})?\b", clean)
            if m.strip().lower() not in {"what", "when", "where", "which", "who", "how", "why", "compare", "list", "show", "find", "explain", "does", "the"}
        )
    )
    entities = list(dict.fromkeys([*ids, *cap_entities]))[:12]

    # Intent classification
    if any(k in lower for k in _UNSUPPORTED_KW):
        intent = QueryIntent.UNSUPPORTED_QUERY
    elif conversation_history and (any(lower.startswith(p) for p in _FOLLOW_UP_PREFIXES) or len(clean.split()) <= 4):
        intent = QueryIntent.CONVERSATION_FOLLOW_UP
    elif any(k in lower for k in _COMPARE_KW):
        intent = QueryIntent.DOCUMENT_COMPARISON
    elif any(k in lower for k in _STRUCTURED_KW):
        intent = QueryIntent.STRUCTURED_DATA_QUERY
    elif any(k in lower for k in _MULTI_HOP_KW):
        intent = QueryIntent.MULTI_HOP_REASONING
    elif ids and len(clean.split()) <= 8:
        intent = QueryIntent.EXACT_KEYWORD_LOOKUP
    elif temporal:
        intent = QueryIntent.TEMPORAL_QUERY
    else:
        intent = QueryIntent.SEMANTIC_SEARCH

    effective = clean
    if enable_rewriting and intent == QueryIntent.CONVERSATION_FOLLOW_UP and conversation_history:
        # Safely prepend prior user topic context without distorting intent
        last_topic = conversation_history[-1].strip()[:140]
        effective = f"{last_topic} — {clean}"

    # Multi-query decomposition for comparative questions
    sub_queries = [effective]
    if enable_rewriting and intent == QueryIntent.DOCUMENT_COMPARISON and " and " in lower:
        parts = [p.strip(" ?.,") for p in re.split(r"\b(?:and|vs\.?|versus)\b", clean, flags=re.IGNORECASE) if len(p.strip()) > 6]
        if len(parts) >= 2:
            sub_queries = [effective, *parts[:2]]

    return ProcessedQuery(
        original_query=query,
        normalized_query=clean,
        effective_query=effective,
        intent=intent,
        entities=entities,
        exact_identifiers=ids,
        temporal_terms=temporal,
        sub_queries=sub_queries,
        prompt_injection_detected=inj,
        injection_signals=signals,
    )
