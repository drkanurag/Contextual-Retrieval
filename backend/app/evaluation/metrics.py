"""Reproducible evaluation framework: retrieval, generation, system metrics, and A-G ablation runner."""

from __future__ import annotations

import math
import random
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from app.chunking.chunkers import chunk_document
from app.citations.validator import AssembledSource
from app.contextualization.engine import LocalExtractiveContextualizer, build_contextualized_text
from app.embeddings.providers import LocalHashedEmbeddingProvider
from app.generation.engine import generate_grounded_answer
from app.indexing.manager import IndexManager
from app.models.entities import EvidenceStatus
from app.parsing.parsers import parse_document
from app.reranking.reranker import LocalCrossScorerReranker, RerankInput, rerank_candidates
from app.retrieval.hybrid import run_hybrid_retrieval
from app.retrieval.query_processor import process_query


def precision_at_k(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    if k <= 0:
        return 0.0
    top = retrieved[:k]
    return sum(1 for item in top if item in relevant) / k


def recall_at_k(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    top = retrieved[:k]
    return sum(1 for item in top if item in relevant) / len(relevant)


def hit_rate_at_k(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    return 1.0 if any(item in relevant for item in retrieved[:k]) else 0.0


def reciprocal_rank(retrieved: Sequence[str], relevant: set[str]) -> float:
    for idx, item in enumerate(retrieved, start=1):
        if item in relevant:
            return 1.0 / idx
    return 0.0


def ndcg_at_k(retrieved: Sequence[str], relevant: set[str], k: int) -> float:
    if not relevant or k <= 0:
        return 0.0
    dcg = 0.0
    for idx, item in enumerate(retrieved[:k], start=1):
        if item in relevant:
            dcg += 1.0 / math.log2(idx + 1)
    ideal_hits = min(len(relevant), k)
    idcg = sum(1.0 / math.log2(idx + 1) for idx in range(1, ideal_hits + 1))
    return (dcg / idcg) if idcg > 0 else 0.0


def average_precision(retrieved: Sequence[str], relevant: set[str]) -> float:
    if not relevant:
        return 0.0
    hits = 0
    total = 0.0
    for idx, item in enumerate(retrieved, start=1):
        if item in relevant:
            hits += 1
            total += hits / idx
    return total / len(relevant)


def percentile(values: Sequence[float], p: float) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    idx = (len(sorted_vals) - 1) * (p / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return round(sorted_vals[lo], 3)
    frac = idx - lo
    return round(sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac, 3)


def bootstrap_ci(values: Sequence[float], *, n_boot: int = 400, seed: int = 42) -> tuple[float, float]:
    """Compute 95% bootstrap confidence interval for the mean."""
    if not values:
        return (0.0, 0.0)
    if len(values) == 1:
        v = round(values[0], 4)
        return (v, v)
    rng = random.Random(seed)
    n = len(values)
    means = []
    for _ in range(n_boot):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    lo = means[int(0.025 * len(means))]
    hi = means[min(len(means) - 1, int(0.975 * len(means)))]
    return (round(lo, 4), round(hi, 4))


@dataclass
class ExperimentConfig:
    code: str
    label: str
    mode: str  # dense | bm25 | hybrid | contextual_dense | contextual_bm25 | contextual_hybrid
    use_reranker: bool = False
    dense_weight: float = 0.55
    bm25_weight: float = 0.45
    rrf_k: int = 60


DEFAULT_EXPERIMENTS: list[ExperimentConfig] = [
    ExperimentConfig("A", "Traditional Dense RAG", "dense", use_reranker=False),
    ExperimentConfig("B", "Standard BM25", "bm25", use_reranker=False),
    ExperimentConfig("C", "Traditional Hybrid (RRF)", "hybrid", use_reranker=False),
    ExperimentConfig("D", "Traditional Hybrid + Rerank", "hybrid", use_reranker=True),
    ExperimentConfig("E", "Contextual Embeddings", "contextual_dense", use_reranker=False),
    ExperimentConfig("F", "Contextual BM25", "contextual_bm25", use_reranker=False),
    ExperimentConfig("G", "Contextual Hybrid (RRF)", "contextual_hybrid", use_reranker=False),
    ExperimentConfig("H", "Contextual Hybrid + Rerank", "contextual_hybrid", use_reranker=True),
]


@dataclass
class CorpusDoc:
    doc_id: str
    title: str
    content: str


@dataclass
class EvalItem:
    query_id: str
    query: str
    relevant_doc_ids: list[str]
    category: str = "general"
    difficulty: str = "medium"
    answerable: bool = True
    expected_keywords: list[str] = field(default_factory=list)


async def run_ablation_benchmark(
    *,
    corpus: list[CorpusDoc],
    eval_items: list[EvalItem],
    experiments: list[ExperimentConfig] | None = None,
    top_k: int = 5,
    chunk_size: int = 380,
    chunk_overlap: int = 48,
) -> dict[str, Any]:
    """Run fully reproducible A-G ablation experiments over an explicit corpus & query set."""
    active_exps = experiments or DEFAULT_EXPERIMENTS
    tenant_id = "benchmark-tenant"
    embedder = LocalHashedEmbeddingProvider()
    contextualizer = LocalExtractiveContextualizer()
    reranker = LocalCrossScorerReranker()
    idx_mgr = IndexManager()

    t_index_start = time.perf_counter()
    chunk_lookup: dict[str, dict[str, Any]] = {}
    authorized_docs = {d.doc_id for d in corpus}

    for doc in corpus:
        parsed = parse_document(
            filename=f"{doc.doc_id}.md",
            extension=".md",
            content=doc.content.encode("utf-8"),
            title=doc.title,
        )
        drafts = chunk_document(
            parsed=parsed,
            document_id=doc.doc_id,
            document_version=1,
            tenant_id=tenant_id,
            source_id=doc.doc_id,
            strategy="structure_aware",
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        for i, ch in enumerate(drafts):
            neighbor = (
                (drafts[i - 1].original_text[-400:] if i > 0 else "")
                + "\n"
                + (drafts[i + 1].original_text[:400] if i + 1 < len(drafts) else "")
            )
            ctx_json, _, _ = await contextualizer.contextualize(
                document_title=ch.document_title,
                document_excerpt=parsed.full_text[:6000],
                section_heading=ch.section_heading,
                page_number=ch.page_number,
                chunk_text=ch.original_text,
                neighbor_context=neighbor,
            )
            ctx_text = build_contextualized_text(ctx_json.contextual_summary, ch.original_text)
            std_vec = embedder.embed_documents([ch.original_text])[0]
            ctx_vec = embedder.embed_documents([ctx_text])[0]
            idx_mgr.index_chunk(
                chunk_id=ch.chunk_id,
                tenant_id=tenant_id,
                document_id=doc.doc_id,
                original_text=ch.original_text,
                contextualized_text=ctx_text,
                model_version=embedder.model_name,
                standard_vector=std_vec,
                contextual_vector=ctx_vec,
            )
            chunk_lookup[ch.chunk_id] = {
                "doc_id": doc.doc_id,
                "title": doc.title,
                "section": ch.section_heading,
                "page": ch.page_number,
                "original_text": ch.original_text,
                "contextualized_text": ctx_text,
                "source_location": ch.source_location,
            }

    index_time_ms = round((time.perf_counter() - t_index_start) * 1000.0, 2)

    summary_rows: list[dict[str, Any]] = []
    failure_cases: list[dict[str, Any]] = []

    for exp in active_exps:
        p_scores: list[float] = []
        r_scores: list[float] = []
        hr_scores: list[float] = []
        mrr_scores: list[float] = []
        ndcg_scores: list[float] = []
        map_scores: list[float] = []
        latencies: list[float] = []
        abstention_correct = 0
        abstention_total = 0
        citation_valid_count = 0
        citation_total_count = 0
        failures = 0

        for item in eval_items:
            t0 = time.perf_counter()
            pq = process_query(item.query, enable_rewriting=True)
            res = await run_hybrid_retrieval(
                processed_query=pq,
                tenant_id=tenant_id,
                authorized_doc_ids=authorized_docs,
                index_manager=idx_mgr,
                embedding_provider=embedder,
                top_k=max(top_k * 2, 10),
                dense_weight=exp.dense_weight,
                bm25_weight=exp.bm25_weight,
                rrf_k=exp.rrf_k,
                mode=exp.mode,
            )
            candidates = res.candidates
            if exp.use_reranker and candidates:
                rr_inputs = [
                    RerankInput(
                        candidate=c,
                        text=chunk_lookup[c.chunk_id]["contextualized_text"] if exp.mode.startswith("contextual_") else chunk_lookup[c.chunk_id]["original_text"],
                        title=chunk_lookup[c.chunk_id]["title"],
                        section=chunk_lookup[c.chunk_id]["section"],
                    )
                    for c in candidates
                ]
                candidates, _, _ = await rerank_candidates(
                    query=item.query,
                    inputs=rr_inputs,
                    top_k=top_k,
                    reranker=reranker,
                    enable_mmr=True,
                )
            else:
                candidates = candidates[:top_k]

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies.append(elapsed_ms)

            # Deduplicate retrieved document IDs in rank order for doc-level retrieval metrics
            retrieved_docs: list[str] = []
            seen_d: set[str] = set()
            for c in candidates:
                did = chunk_lookup[c.chunk_id]["doc_id"]
                if did not in seen_d:
                    seen_d.add(did)
                    retrieved_docs.append(did)

            if not item.answerable:
                abstention_total += 1
                sources = [
                    AssembledSource(
                        source_id=f"S{i}",
                        chunk_id=c.chunk_id,
                        document_id=chunk_lookup[c.chunk_id]["doc_id"],
                        document_version=1,
                        title=chunk_lookup[c.chunk_id]["title"],
                        page_number=chunk_lookup[c.chunk_id]["page"],
                        section=chunk_lookup[c.chunk_id]["section"],
                        original_text=chunk_lookup[c.chunk_id]["original_text"],
                        source_location=chunk_lookup[c.chunk_id]["source_location"],
                    )
                    for i, c in enumerate(candidates, start=1)
                ]
                gen = await generate_grounded_answer(query=item.query, intent=pq.intent, sources=sources)
                if gen.evidence_status == EvidenceStatus.INSUFFICIENT_EVIDENCE.value:
                    abstention_correct += 1
                continue

            relevant = set(item.relevant_doc_ids)
            pk = precision_at_k(retrieved_docs, relevant, top_k)
            rk = recall_at_k(retrieved_docs, relevant, top_k)
            hk = hit_rate_at_k(retrieved_docs, relevant, top_k)
            rr = reciprocal_rank(retrieved_docs, relevant)
            nk = ndcg_at_k(retrieved_docs, relevant, top_k)
            ap = average_precision(retrieved_docs, relevant)

            p_scores.append(pk)
            r_scores.append(rk)
            hr_scores.append(hk)
            mrr_scores.append(rr)
            ndcg_scores.append(nk)
            map_scores.append(ap)

            if hk == 0.0:
                failures += 1
                failure_cases.append(
                    {
                        "experiment": exp.code,
                        "query_id": item.query_id,
                        "query": item.query,
                        "category": item.category,
                        "expected_docs": item.relevant_doc_ids,
                        "retrieved_docs": retrieved_docs[:top_k],
                    }
                )

            # Verify citation validity on representative final config
            if exp.code == active_exps[-1].code:
                sources = [
                    AssembledSource(
                        source_id=f"S{i}",
                        chunk_id=c.chunk_id,
                        document_id=chunk_lookup[c.chunk_id]["doc_id"],
                        document_version=1,
                        title=chunk_lookup[c.chunk_id]["title"],
                        page_number=chunk_lookup[c.chunk_id]["page"],
                        section=chunk_lookup[c.chunk_id]["section"],
                        original_text=chunk_lookup[c.chunk_id]["original_text"],
                        source_location=chunk_lookup[c.chunk_id]["source_location"],
                    )
                    for i, c in enumerate(candidates, start=1)
                ]
                gen = await generate_grounded_answer(query=item.query, intent=pq.intent, sources=sources)
                citation_total_count += len(gen.citations) + len(gen.rejected_citations)
                citation_valid_count += sum(1 for cit in gen.citations if cit.verified)

        n_ans = max(len(mrr_scores), 1)
        mrr_mean = sum(mrr_scores) / n_ans
        ci_lo, ci_hi = bootstrap_ci(mrr_scores)
        summary_rows.append(
            {
                "code": exp.code,
                "label": exp.label,
                "mode": exp.mode,
                "use_reranker": exp.use_reranker,
                "precision_at_k": round(sum(p_scores) / n_ans, 4),
                "recall_at_k": round(sum(r_scores) / n_ans, 4),
                "hit_rate_at_k": round(sum(hr_scores) / n_ans, 4),
                "mrr": round(mrr_mean, 4),
                "mrr_ci95": [ci_lo, ci_hi],
                "ndcg_at_k": round(sum(ndcg_scores) / n_ans, 4),
                "map": round(sum(map_scores) / n_ans, 4),
                "retrieval_failure_rate": round(failures / n_ans, 4),
                "abstention_accuracy": round(abstention_correct / abstention_total, 4) if abstention_total else None,
                "citation_validation_acceptance_rate": (
                    round(citation_valid_count / citation_total_count, 4) if citation_total_count else None
                ),
                "citation_accuracy": round(citation_valid_count / citation_total_count, 4) if citation_total_count else None,
                "latency_p50_ms": percentile(latencies, 50),
                "latency_p95_ms": percentile(latencies, 95),
                "latency_p99_ms": percentile(latencies, 99),
            }
        )

    def _git_sha() -> str:
        try:
            return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], stderr=subprocess.DEVNULL).decode().strip()
        except Exception:
            return "unknown"

    def _git_dirty() -> bool:
        try:
            return bool(subprocess.check_output(["git", "status", "--porcelain"], stderr=subprocess.DEVNULL).decode().strip())
        except Exception:
            return False

    return {
        "top_k": top_k,
        "git_commit": _git_sha(),
        "git_dirty": _git_dirty(),
        "corpus_doc_count": len(corpus),
        "total_chunks_indexed": len(chunk_lookup),
        "index_build_time_ms": index_time_ms,
        "eval_query_count": len(eval_items),
        "answerable_query_count": sum(1 for e in eval_items if e.answerable),
        "unanswerable_query_count": sum(1 for e in eval_items if not e.answerable),
        "models": {
            "embedding": embedder.model_name,
            "contextualizer": contextualizer.model_name,
            "reranker": reranker.model_name,
            "generator": "local-grounded-synthesizer-v1",
        },
        "disclosure": (
            "Measured using zero-API deterministic local providers (local-hashed-ngram-v1, "
            "local-extractive-v1, local-lexical-semantic-reranker-v1) on the project's bundled "
            "evaluation dataset. Neural models (e.g., BGE-M3, Voyage Context, BGE Reranker) "
            "are expected to differ significantly on deep semantic paraphrase tasks."
        ),
        "experiments": summary_rows,
        "failure_cases": failure_cases[:50],
    }
