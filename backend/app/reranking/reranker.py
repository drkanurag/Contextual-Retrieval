"""Cross-encoder reranking interface, local calibrated cross-scorer, MMR diversity, and fallback."""

from __future__ import annotations

import asyncio
import math
import re
import time
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.config.settings import Settings, get_settings
from app.core.logging import get_logger
from app.indexing.bm25 import tokenize_bm25
from app.retrieval.hybrid import FusedCandidate

logger = get_logger(__name__)


@dataclass
class RerankInput:
    candidate: FusedCandidate
    text: str
    title: str = ""
    section: str = ""


class RerankerProvider(Protocol):
    model_name: str

    def score_pairs(self, query: str, inputs: list[RerankInput]) -> list[float]: ...


def _jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class LocalCrossScorerReranker:
    """Zero-API calibrated multi-signal reranker.

    Combines exact-phrase match, query-term coverage, exact-ID hit bonus,
    heading/title match, normalized dense & BM25 signals, and compactness bonus.
    Note: scores are relative ranking signals, NOT calibrated answer probabilities.
    """

    def __init__(self, model_name: str = "local-lexical-semantic-reranker-v1") -> None:
        self.model_name = model_name

    def score_pairs(self, query: str, inputs: list[RerankInput]) -> list[float]:
        q_lower = query.strip().lower()
        q_tokens = list(dict.fromkeys(tokenize_bm25(query, expand_synonyms=False)))
        q_ids = {t for t in q_tokens if any(ch.isdigit() for ch in t) or "-" in t or "_" in t}
        max_bm25 = max((inp.candidate.bm25_score or 0.0) for inp in inputs) if inputs else 1.0
        max_bm25 = max(max_bm25, 1e-6)
        max_rrf = max((inp.candidate.rrf_score for inp in inputs), default=1.0)
        max_rrf = max(max_rrf, 1e-6)

        scores: list[float] = []
        for inp in inputs:
            doc_lower = inp.text.lower()
            meta_lower = f"{inp.title} {inp.section}".lower()
            d_tokens = set(tokenize_bm25(inp.text, expand_synonyms=False))
            m_tokens = set(tokenize_bm25(meta_lower, expand_synonyms=False))

            coverage = sum(1 for t in q_tokens if t in d_tokens) / max(len(q_tokens), 1)
            meta_cov = sum(1 for t in q_tokens if t in m_tokens) / max(len(q_tokens), 1)
            id_hit = (sum(1 for t in q_ids if t in d_tokens or t in doc_lower) / len(q_ids)) if q_ids else 0.0
            exact_phrase = 1.0 if (len(q_lower) >= 6 and q_lower in doc_lower) else 0.0

            # Bigram proximity overlap
            q_bigrams = {f"{q_tokens[i]}_{q_tokens[i+1]}" for i in range(len(q_tokens) - 1)}
            d_list = tokenize_bm25(inp.text, expand_synonyms=False)
            d_bigrams = {f"{d_list[i]}_{d_list[i+1]}" for i in range(len(d_list) - 1)}
            bg_score = (len(q_bigrams & d_bigrams) / len(q_bigrams)) if q_bigrams else 0.0

            norm_dense = max(0.0, inp.candidate.dense_score or 0.0)
            norm_bm25 = (inp.candidate.bm25_score or 0.0) / max_bm25
            norm_rrf = inp.candidate.rrf_score / max_rrf

            raw = (
                0.28 * norm_rrf
                + 0.22 * coverage
                + 0.14 * norm_dense
                + 0.10 * norm_bm25
                + 0.10 * bg_score
                + 0.08 * meta_cov
                + 0.08 * exact_phrase
                + (0.18 * id_hit if q_ids else 0.0)
            )
            # Sigmoid-free bounded ranking score in [0, 1]
            scores.append(round(float(min(1.0, max(0.0, raw))), 6))
        return scores


class CohereRerankerAdapter:
    """Optional Cohere Rerank API adapter (opt-in via COHERE_API_KEY)."""

    def __init__(self, settings: Settings) -> None:
        self.model_name = settings.reranker_model_name or "rerank-v3.5"
        self.api_key = settings.cohere_api_key

    def score_pairs(self, query: str, inputs: list[RerankInput]) -> list[float]:
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {
            "model": self.model_name,
            "query": query,
            "documents": [inp.text for inp in inputs],
            "top_n": len(inputs),
        }
        with httpx.Client(timeout=15.0) as client:
            resp = client.post("https://api.cohere.com/v2/rerank", headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        scores = [0.0] * len(inputs)
        for item in data.get("results", []):
            scores[int(item["index"])] = float(item["relevance_score"])
        return scores


def get_reranker(settings: Settings | None = None) -> RerankerProvider | None:
    cfg = settings or get_settings()
    if cfg.reranker_provider == "none":
        return None
    if cfg.reranker_provider == "cohere" and cfg.cohere_api_key:
        return CohereRerankerAdapter(cfg)
    return LocalCrossScorerReranker(model_name=cfg.reranker_model_name)


def apply_mmr_diversity(
    scored_inputs: list[tuple[RerankInput, float]],
    *,
    top_k: int,
    lambda_mult: float = 0.7,
    dedup_threshold: float = 0.92,
) -> list[tuple[FusedCandidate, float]]:
    """Apply Maximal Marginal Relevance and near-duplicate filtering."""
    if not scored_inputs:
        return []
    token_sets = [set(re.findall(r"[a-z0-9_]{3,}", inp.text.lower())) for inp, _ in scored_inputs]
    max_s = max(s for _, s in scored_inputs) or 1.0
    rel_scores = [s / max_s for _, s in scored_inputs]

    selected_indices: list[int] = []
    remaining = list(range(len(scored_inputs)))

    while remaining and len(selected_indices) < top_k:
        best_idx = -1
        best_mmr = -math.inf
        for idx in remaining:
            if not selected_indices:
                mmr = rel_scores[idx]
            else:
                max_sim = max(_jaccard_similarity(token_sets[idx], token_sets[s]) for s in selected_indices)
                if max_sim >= dedup_threshold:
                    continue
                mmr = lambda_mult * rel_scores[idx] - (1.0 - lambda_mult) * max_sim
            if mmr > best_mmr:
                best_mmr = mmr
                best_idx = idx
        if best_idx == -1:
            break
        selected_indices.append(best_idx)
        remaining.remove(best_idx)

    return [(scored_inputs[i][0].candidate, scored_inputs[i][1]) for i in selected_indices]


async def rerank_candidates(
    *,
    query: str,
    inputs: list[RerankInput],
    top_k: int = 10,
    reranker: RerankerProvider | None = None,
    enable_mmr: bool = True,
    mmr_lambda: float = 0.7,
    timeout_seconds: float = 10.0,
) -> tuple[list[FusedCandidate], float, bool]:
    """Rerank candidates with timeout fallback to original authorized RRF order.

    Returns `(ranked_candidates, latency_ms, used_fallback)`.
    """
    if not inputs:
        return [], 0.0, False
    t0 = time.perf_counter()
    if reranker is None:
        ranked = [inp.candidate for inp in inputs[:top_k]]
        for idx, cand in enumerate(ranked, start=1):
            cand.final_rank = idx
        return ranked, round((time.perf_counter() - t0) * 1000.0, 3), False

    try:
        scores = await asyncio.wait_for(
            asyncio.to_thread(reranker.score_pairs, query, inputs),
            timeout=timeout_seconds,
        )
        scored = sorted(
            zip(inputs, scores, strict=True),
            key=lambda item: (-item[1], item[0].candidate.final_rank),
        )
        if enable_mmr:
            selected = apply_mmr_diversity(scored, top_k=top_k, lambda_mult=mmr_lambda)
        else:
            selected = [(inp.candidate, sc) for inp, sc in scored[:top_k]]
        out: list[FusedCandidate] = []
        for rank, (cand, sc) in enumerate(selected, start=1):
            cand.rerank_score = round(float(sc), 6)
            cand.final_rank = rank
            out.append(cand)
        return out, round((time.perf_counter() - t0) * 1000.0, 3), False
    except Exception as exc:
        logger.warning("Reranker failed or timed out (%s); falling back to RRF ranking.", exc)
        fallback = [inp.candidate for inp in inputs[:top_k]]
        for idx, cand in enumerate(fallback, start=1):
            cand.final_rank = idx
        return fallback, round((time.perf_counter() - t0) * 1000.0, 3), True
