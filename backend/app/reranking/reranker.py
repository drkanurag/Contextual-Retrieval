"""Cross-encoder reranking interfaces with honest provider selection, MMR diversity, and fallback."""

from __future__ import annotations

import asyncio
import math
import re
import time
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.config.settings import Settings, get_settings
from app.core.exceptions import ExternalProviderError
from app.core.logging import get_logger
from app.core.resilience import get_circuit_breaker
from app.indexing.bm25 import tokenize_bm25
from app.monitoring.metrics import PROVIDER_FALLBACKS_TOTAL
from app.retrieval.hybrid import FusedCandidate

logger = get_logger(__name__)


@dataclass
class RerankInput:
    candidate: FusedCandidate
    text: str
    title: str = ""
    section: str = ""


class RerankerProvider(Protocol):
    provider_name: str
    model_name: str

    def score_pairs(self, query: str, inputs: list[RerankInput]) -> list[float]: ...


def _jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class LocalCrossScorerReranker:
    """Zero-API multi-signal lexical/structural reranker (NOT a neural cross-encoder)."""

    provider_name = "local_cross_scorer"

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
            d_list = tokenize_bm25(inp.text, expand_synonyms=False)
            d_tokens = set(d_list)
            m_tokens = set(tokenize_bm25(meta_lower, expand_synonyms=False))

            coverage = sum(1 for t in q_tokens if t in d_tokens) / max(len(q_tokens), 1)
            meta_cov = sum(1 for t in q_tokens if t in m_tokens) / max(len(q_tokens), 1)
            id_hit = (sum(1 for t in q_ids if t in d_tokens or t in doc_lower) / len(q_ids)) if q_ids else 0.0
            exact_phrase = 1.0 if (len(q_lower) >= 6 and q_lower in doc_lower) else 0.0

            q_bigrams = {f"{q_tokens[i]}_{q_tokens[i+1]}" for i in range(len(q_tokens) - 1)}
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
            scores.append(round(float(min(1.0, max(0.0, raw))), 6))
        return scores


class BGERerankerProvider:
    """Self-hosted neural CrossEncoder reranker (requires `sentence-transformers`)."""

    provider_name = "bge_reranker"

    def __init__(self, settings: Settings) -> None:
        try:
            from sentence_transformers import CrossEncoder  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ExternalProviderError(
                "BGE CrossEncoder requires 'sentence-transformers'. Install with `pip install '.[neural]'`."
            ) from exc
        self.model_name = settings.reranker_model_name or "BAAI/bge-reranker-v2-m3"
        self._model = CrossEncoder(self.model_name)

    def score_pairs(self, query: str, inputs: list[RerankInput]) -> list[float]:
        if not inputs:
            return []
        pairs = [(query, inp.text) for inp in inputs]
        raw = self._model.predict(pairs)
        return [round(float(s), 6) for s in raw]


class CohereRerankerAdapter:
    """Cohere Rerank API adapter (opt-in via COHERE_API_KEY)."""

    provider_name = "cohere"

    def __init__(self, settings: Settings) -> None:
        if not settings.cohere_api_key:
            raise ExternalProviderError("COHERE_API_KEY is required for cohere reranker.")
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
        breaker = get_circuit_breaker(f"rr:{self.provider_name}:{self.model_name}")
        token = breaker.before_call()
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post("https://api.cohere.com/v2/rerank", headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            scores = [0.0] * len(inputs)
            for item in data.get("results", []):
                scores[int(item["index"])] = float(item["relevance_score"])
        except Exception:
            breaker.record_failure(token)
            raise
        breaker.record_success(token)
        return scores


class VoyageRerankerAdapter:
    """Voyage AI Rerank API adapter (opt-in via VOYAGE_API_KEY)."""

    provider_name = "voyage"

    def __init__(self, settings: Settings) -> None:
        if not settings.voyage_api_key:
            raise ExternalProviderError("VOYAGE_API_KEY is required for voyage reranker.")
        self.model_name = settings.reranker_model_name or "rerank-2"
        self.api_key = settings.voyage_api_key

    def score_pairs(self, query: str, inputs: list[RerankInput]) -> list[float]:
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {
            "model": self.model_name,
            "query": query,
            "documents": [inp.text for inp in inputs],
            "top_k": len(inputs),
        }
        breaker = get_circuit_breaker(f"rr:{self.provider_name}:{self.model_name}")
        token = breaker.before_call()
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post("https://api.voyageai.com/v1/rerank", headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            scores = [0.0] * len(inputs)
            for item in data.get("data", []):
                scores[int(item["index"])] = float(item["relevance_score"])
        except Exception:
            breaker.record_failure(token)
            raise
        breaker.record_success(token)
        return scores


def get_reranker(settings: Settings | None = None) -> RerankerProvider | None:
    """Strictly instantiate the configured reranker — never silently fall through."""
    cfg = settings or get_settings()
    choice = cfg.reranker_provider
    if choice == "none":
        return None
    if choice == "cohere":
        return CohereRerankerAdapter(cfg)
    if choice == "voyage":
        return VoyageRerankerAdapter(cfg)
    if choice == "bge_reranker":
        return BGERerankerProvider(cfg)
    if choice == "local_cross_scorer":
        return LocalCrossScorerReranker(model_name=cfg.reranker_model_name)
    raise ExternalProviderError(f"Unsupported reranker_provider: {choice!r}")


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
    """Rerank candidates with timeout fallback to original authorized RRF order."""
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
        logger.warning("Reranker '%s' failed (%s); falling back to RRF ranking.", reranker.provider_name, exc)
        PROVIDER_FALLBACKS_TOTAL.labels(component="reranker", requested_provider=reranker.provider_name).inc()
        fallback = [inp.candidate for inp in inputs[:top_k]]
        for idx, cand in enumerate(fallback, start=1):
            cand.final_rank = idx
        return fallback, round((time.perf_counter() - t0) * 1000.0, 3), True
