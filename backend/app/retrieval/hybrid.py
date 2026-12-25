"""Weighted Reciprocal Rank Fusion and explicit-mode authorization-scoped Hybrid Retrieval."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from math import isfinite

from app.embeddings.providers import EmbeddingProvider
from app.indexing.manager import IndexManager
from app.retrieval.query_processor import ProcessedQuery, QueryIntent

VALID_MODES: frozenset[str] = frozenset({
    "dense",
    "bm25",
    "hybrid",
    "contextual_dense",
    "contextual_bm25",
    "contextual_hybrid",
})


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[str]],
    weights: Sequence[float] | None = None,
    k: int = 60,
) -> list[tuple[str, float]]:
    """Deterministic Weighted Reciprocal Rank Fusion.

    Validates k > 0, weight count, finiteness, non-negativity, deduplicates within
    each list, skips zero-weight lists, and breaks ties by `str(doc_id)`.
    """
    if k <= 0:
        raise ValueError("k must be positive")

    if weights is None:
        weights = [1.0] * len(ranked_lists)

    if len(weights) != len(ranked_lists):
        raise ValueError("Weight count mismatch")

    if any(not isfinite(w) or w < 0 for w in weights):
        raise ValueError("Invalid weights")

    scores: dict[str, float] = defaultdict(float)

    for documents, weight in zip(ranked_lists, weights, strict=True):
        if weight == 0.0:
            continue
        seen: set[str] = set()
        for rank, document_id in enumerate(documents, start=1):
            if document_id in seen:
                continue
            seen.add(document_id)
            scores[document_id] += weight / (k + rank)

    return sorted(scores.items(), key=lambda item: (-item[1], str(item[0])))


@dataclass
class FusedCandidate:
    chunk_id: str
    dense_rank: int | None = None
    dense_score: float | None = None
    bm25_rank: int | None = None
    bm25_score: float | None = None
    rrf_score: float = 0.0
    rerank_score: float | None = None
    final_rank: int = 0
    matched_terms: list[str] = field(default_factory=list)


@dataclass
class HybridRetrievalResult:
    candidates: list[FusedCandidate]
    stage_latencies_ms: dict[str, float]
    dense_count: int
    bm25_count: int
    mode: str
    used_contextual_index: bool


async def run_hybrid_retrieval(
    *,
    processed_query: ProcessedQuery,
    tenant_id: str,
    authorized_doc_ids: set[str],
    index_manager: IndexManager,
    embedding_provider: EmbeddingProvider | None = None,
    top_k: int = 20,
    dense_weight: float = 0.55,
    bm25_weight: float = 0.45,
    rrf_k: int = 60,
    min_dense_similarity: float = 0.01,
    min_score_threshold: float = 0.0,
    mode: str = "contextual_hybrid",
) -> HybridRetrievalResult:
    """Execute explicit-mode authorization-scoped dense and/or BM25 retrieval in parallel.

    `mode` unambiguously selects both the retrieval branches and the index family:
    - `dense`, `bm25`, `hybrid` -> standard (`original_text`) indexes ONLY.
    - `contextual_dense`, `contextual_bm25`, `contextual_hybrid` -> contextualized indexes ONLY.
    """
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported retrieval mode: {mode!r}. Expected one of {sorted(VALID_MODES)}")

    if not isfinite(dense_weight) or dense_weight < 0 or not isfinite(bm25_weight) or bm25_weight < 0:
        raise ValueError("Retrieval weights must be finite and non-negative.")

    use_dense = mode in ("dense", "hybrid", "contextual_dense", "contextual_hybrid")
    use_bm25 = mode in ("bm25", "hybrid", "contextual_bm25", "contextual_hybrid")
    ctx_flag = mode.startswith("contextual_")

    if use_dense and embedding_provider is None:
        raise ValueError(f"Embedding provider is required for retrieval mode {mode!r}.")

    active_dw = dense_weight if use_dense else 0.0
    active_bw = bm25_weight if use_bm25 else 0.0
    # Ensure single-branch modes always run even if caller passed 0 for the active branch
    if use_dense and not use_bm25 and active_dw == 0.0:
        active_dw = 1.0
    if use_bm25 and not use_dense and active_bw == 0.0:
        active_bw = 1.0
    if use_dense and use_bm25 and active_dw == 0.0 and active_bw == 0.0:
        raise ValueError("Hybrid retrieval requires at least one positively weighted active branch.")

    if not authorized_doc_ids:
        return HybridRetrievalResult(
            candidates=[],
            stage_latencies_ms={},
            dense_count=0,
            bm25_count=0,
            mode=mode,
            used_contextual_index=ctx_flag,
        )

    stage_ms: dict[str, float] = {}
    pool_k = max(top_k * 3, 30)

    eff_dense_w = active_dw
    eff_bm25_w = active_bw
    if use_dense and use_bm25 and processed_query.intent == QueryIntent.EXACT_KEYWORD_LOOKUP:
        eff_dense_w = max(0.0, active_dw * 0.7)
        eff_bm25_w = active_bw * 1.4

    vec_idx = index_manager.vector_contextual if ctx_flag else index_manager.vector_standard
    bm25_idx = index_manager.bm25_contextual if ctx_flag else index_manager.bm25_standard

    async def _dense_branch():
        assert embedding_provider is not None
        t0 = time.perf_counter()
        q_vec = await asyncio.to_thread(embedding_provider.embed_query, processed_query.effective_query)
        hits = await asyncio.to_thread(
            vec_idx.search,
            q_vec,
            tenant_id=tenant_id,
            authorized_doc_ids=authorized_doc_ids,
            model_version=embedding_provider.model_name,
            top_k=pool_k,
            min_score=min_dense_similarity,
        )
        return hits, (time.perf_counter() - t0) * 1000.0

    async def _bm25_branch():
        t0 = time.perf_counter()
        hits = await asyncio.to_thread(
            bm25_idx.search,
            processed_query.effective_query,
            tenant_id=tenant_id,
            authorized_doc_ids=authorized_doc_ids,
            top_k=pool_k,
        )
        return hits, (time.perf_counter() - t0) * 1000.0

    dense_hits = []
    bm25_hits = []
    tasks = []
    if use_dense and eff_dense_w > 0:
        tasks.append(("dense", _dense_branch()))
    if use_bm25 and eff_bm25_w > 0:
        tasks.append(("bm25", _bm25_branch()))

    results = await asyncio.gather(*(coro for _, coro in tasks))
    for (name, _), (hits, elapsed) in zip(tasks, results, strict=True):
        stage_ms[f"{name}_ms"] = round(elapsed, 3)
        if name == "dense":
            dense_hits = hits
        else:
            bm25_hits = hits

    t_fuse = time.perf_counter()
    dense_map = {h.chunk_id: h for h in dense_hits}
    bm25_map = {h.chunk_id: h for h in bm25_hits}

    ranked_lists: list[list[str]] = []
    weights: list[float] = []
    if dense_hits and eff_dense_w > 0:
        ranked_lists.append([h.chunk_id for h in dense_hits])
        weights.append(eff_dense_w)
    if bm25_hits and eff_bm25_w > 0:
        ranked_lists.append([h.chunk_id for h in bm25_hits])
        weights.append(eff_bm25_w)

    if not ranked_lists:
        return HybridRetrievalResult(
            candidates=[],
            stage_latencies_ms=stage_ms,
            dense_count=len(dense_hits),
            bm25_count=len(bm25_hits),
            mode=mode,
            used_contextual_index=ctx_flag,
        )

    fused = reciprocal_rank_fusion(ranked_lists, weights=weights, k=rrf_k)
    stage_ms["rrf_ms"] = round((time.perf_counter() - t_fuse) * 1000.0, 3)

    candidates: list[FusedCandidate] = []
    for cid, rrf_score in fused:
        if rrf_score < min_score_threshold:
            continue
        dh = dense_map.get(cid)
        bh = bm25_map.get(cid)
        candidates.append(
            FusedCandidate(
                chunk_id=cid,
                dense_rank=dh.rank if dh else None,
                dense_score=dh.score if dh else None,
                bm25_rank=bh.rank if bh else None,
                bm25_score=bh.score if bh else None,
                rrf_score=round(rrf_score, 6),
                final_rank=len(candidates) + 1,
                matched_terms=bh.matched_terms if bh else [],
            )
        )
        if len(candidates) >= top_k:
            break

    return HybridRetrievalResult(
        candidates=candidates,
        stage_latencies_ms=stage_ms,
        dense_count=len(dense_hits),
        bm25_count=len(bm25_hits),
        mode=mode,
        used_contextual_index=ctx_flag,
    )
