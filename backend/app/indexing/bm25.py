"""Contextual & Standard BM25Okapi inverted index with exact-identifier preservation."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

_LEX_TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:[-_./][A-Za-z0-9]+)*")
_DEFAULT_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "he",
    "in", "is", "it", "its", "of", "on", "that", "the", "to", "was", "were", "will", "with",
})

_DEFAULT_SYNONYMS: dict[str, list[str]] = {
    "sop": ["procedure", "standard operating procedure"],
    "sla": ["service level agreement"],
    "rpo": ["recovery point objective"],
    "rto": ["recovery time objective"],
    "temp": ["temperature"],
    "alarm": ["alert"],
}


def tokenize_bm25(
    text: str,
    *,
    stopwords: frozenset[str] = _DEFAULT_STOPWORDS,
    expand_synonyms: bool = False,
) -> list[str]:
    """Tokenize preserving equipment IDs, codes, versions, and technical symbols."""
    tokens: list[str] = []
    for match in _LEX_TOKEN_RE.findall(text):
        low = match.lower()
        is_identifier = any(ch.isdigit() for ch in low) or ("-" in low) or ("_" in low) or ("." in low)
        if not is_identifier and low in stopwords:
            continue
        tokens.append(low)
        # Also index sub-parts of hyphen/underscore codes (e.g. PUMP-104B -> pump, 104b)
        if "-" in low or "_" in low:
            for part in re.split(r"[-_]", low):
                if part and part not in stopwords:
                    tokens.append(part)
        if expand_synonyms and low in _DEFAULT_SYNONYMS:
            for syn in _DEFAULT_SYNONYMS[low]:
                for st in _LEX_TOKEN_RE.findall(syn.lower()):
                    if st not in stopwords:
                        tokens.append(st)
    return tokens


@dataclass
class BM25Hit:
    chunk_id: str
    score: float
    rank: int
    matched_terms: list[str]


class BM25InvertedIndex:
    """In-memory BM25Okapi inverted index supporting auth-scoped search and phrase boost."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._postings: dict[str, dict[str, int]] = defaultdict(dict)
        self._doc_lengths: dict[str, int] = {}
        self._doc_texts_lower: dict[str, str] = {}
        self._doc_meta: dict[str, tuple[str, str]] = {}  # chunk_id -> (tenant_id, document_id)
        self._avgdl: float = 0.0

    def __len__(self) -> int:
        return len(self._doc_lengths)

    def clear(self) -> None:
        self._postings.clear()
        self._doc_lengths.clear()
        self._doc_texts_lower.clear()
        self._doc_meta.clear()
        self._avgdl = 0.0

    def _recalc_avgdl(self) -> None:
        if not self._doc_lengths:
            self._avgdl = 0.0
        else:
            self._avgdl = sum(self._doc_lengths.values()) / len(self._doc_lengths)

    def add_chunk(self, chunk_id: str, text: str, *, tenant_id: str, document_id: str) -> None:
        if chunk_id in self._doc_lengths:
            self.remove_chunk(chunk_id)
        tokens = tokenize_bm25(text, expand_synonyms=False)
        self._doc_lengths[chunk_id] = max(1, len(tokens))
        self._doc_texts_lower[chunk_id] = text.lower()
        self._doc_meta[chunk_id] = (tenant_id, document_id)
        tf_map = Counter(tokens)
        for term, tf in tf_map.items():
            self._postings[term][chunk_id] = tf
        self._recalc_avgdl()

    def remove_chunk(self, chunk_id: str) -> None:
        if chunk_id not in self._doc_lengths:
            return
        text_lower = self._doc_texts_lower.pop(chunk_id, "")
        for term in set(tokenize_bm25(text_lower)):
            posting = self._postings.get(term)
            if posting and chunk_id in posting:
                del posting[chunk_id]
                if not posting:
                    del self._postings[term]
        self._doc_lengths.pop(chunk_id, None)
        self._doc_meta.pop(chunk_id, None)
        self._recalc_avgdl()

    def remove_document(self, tenant_id: str, document_id: str) -> int:
        to_remove = [cid for cid, meta in self._doc_meta.items() if meta == (tenant_id, document_id)]
        for cid in to_remove:
            self.remove_chunk(cid)
        return len(to_remove)

    def search(
        self,
        query: str,
        *,
        tenant_id: str,
        authorized_doc_ids: set[str],
        top_k: int = 20,
        phrase_boost: float = 1.25,
    ) -> list[BM25Hit]:
        """Execute authorization-scoped BM25Okapi scoring over permitted chunks only."""
        if not authorized_doc_ids or not self._doc_lengths:
            return []

        q_tokens = tokenize_bm25(query, expand_synonyms=True)
        if not q_tokens:
            return []

        n_docs = len(self._doc_lengths)
        avgdl = max(self._avgdl, 1.0)
        scores: dict[str, float] = defaultdict(float)
        matched: dict[str, set[str]] = defaultdict(set)
        q_lower = query.strip().lower()
        unique_q = list(dict.fromkeys(q_tokens))

        for term in unique_q:
            posting = self._postings.get(term)
            if not posting:
                continue
            df = len(posting)
            idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
            for cid, tf in posting.items():
                meta = self._doc_meta.get(cid)
                if meta is None or meta[0] != tenant_id or meta[1] not in authorized_doc_ids:
                    continue
                dl = self._doc_lengths[cid]
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / avgdl))
                scores[cid] += idf * ((tf * (self.k1 + 1.0)) / max(denom, 1e-9))
                matched[cid].add(term)

        # Phrase match boost for multi-word exact queries
        if len(q_lower) >= 6 and " " in q_lower:
            for cid in list(scores.keys()):
                if q_lower in self._doc_texts_lower.get(cid, ""):
                    scores[cid] *= phrase_boost

        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:top_k]
        return [
            BM25Hit(chunk_id=cid, score=round(score, 6), rank=i, matched_terms=sorted(matched[cid]))
            for i, (cid, score) in enumerate(ranked, start=1)
        ]
