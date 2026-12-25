"""Immutable prebuilt public demo corpus & precomputed index singleton.

Built at most once outside per-request paths so `/api/v1/demo/compare` never
re-parses, re-contextualizes, or re-embeds the corpus on every incoming request.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from app.chunking.chunkers import chunk_document
from app.contextualization.engine import LocalExtractiveContextualizer, build_contextualized_text
from app.embeddings.providers import LocalHashedEmbeddingProvider
from app.indexing.manager import IndexManager
from app.parsing.parsers import parse_document
from app.reranking.reranker import LocalCrossScorerReranker, RerankInput, rerank_candidates
from app.retrieval.hybrid import run_hybrid_retrieval
from app.retrieval.query_processor import process_query

_CORPUS_CANDIDATES = [
    Path(__file__).resolve().parents[3] / "research" / "evaluation_datasets" / "benchmark_corpus.json",
    Path("/app/research/evaluation_datasets/benchmark_corpus.json"),
]
_REPORT_CANDIDATES = [
    Path(__file__).resolve().parents[3] / "research" / "benchmarks" / "latest_benchmark_results.json",
    Path("/app/research/benchmarks/latest_benchmark_results.json"),
]


class PrebuiltDemoService:
    """Thread-safe lazily initialized, immutable public demonstration index."""

    TENANT_ID = "public-demo-isolated"

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._initialized = False
        self.embedder = LocalHashedEmbeddingProvider()
        self.contextualizer = LocalExtractiveContextualizer()
        self.reranker = LocalCrossScorerReranker()
        self.index_manager = IndexManager()
        self.authorized_docs: set[str] = set()
        self.chunk_meta: dict[str, dict[str, Any]] = {}
        self.sample_documents: list[dict[str, str]] = []
        self.build_time_ms: float = 0.0
        self.dataset_version: str = "1.0.0"

    def _find_file(self, candidates: list[Path]) -> Path | None:
        for p in candidates:
            if p.exists():
                return p
        return None

    async def ensure_initialized(self) -> None:
        if self._initialized:
            return
        async with self._lock:
            if self._initialized:
                return
            corpus_path = self._find_file(_CORPUS_CANDIDATES)
            if corpus_path is None:
                raise FileNotFoundError("Synthetic demo corpus file not found.")
            t0 = time.perf_counter()
            raw = json.loads(corpus_path.read_text(encoding="utf-8"))
            self.dataset_version = str(raw.get("version", "1.0.0"))
            self.sample_documents = [
                {"doc_id": d["doc_id"], "title": d["title"]} for d in raw["documents"][:6]
            ]
            self.authorized_docs = {d["doc_id"] for d in raw["documents"]}

            for d in raw["documents"]:
                parsed = parse_document(
                    filename=f"{d['doc_id']}.md",
                    extension=".md",
                    content=d["content"].encode("utf-8"),
                    title=d["title"],
                )
                drafts = chunk_document(
                    parsed=parsed,
                    document_id=d["doc_id"],
                    document_version=1,
                    tenant_id=self.TENANT_ID,
                    source_id=d["doc_id"],
                    strategy="structure_aware",
                    chunk_size=380,
                    chunk_overlap=48,
                )
                for i, ch in enumerate(drafts):
                    neighbor = (
                        (drafts[i - 1].original_text[-400:] if i > 0 else "")
                        + "\n"
                        + (drafts[i + 1].original_text[:400] if i + 1 < len(drafts) else "")
                    )
                    ctx_json, _, _ = await self.contextualizer.contextualize(
                        document_title=ch.document_title,
                        document_excerpt=parsed.full_text[:4000],
                        section_heading=ch.section_heading,
                        page_number=ch.page_number,
                        chunk_text=ch.original_text,
                        neighbor_context=neighbor,
                    )
                    ctx_text = build_contextualized_text(ctx_json.contextual_summary, ch.original_text)
                    sv = self.embedder.embed_documents([ch.original_text])[0]
                    cv = self.embedder.embed_documents([ctx_text])[0]
                    self.index_manager.index_chunk(
                        chunk_id=ch.chunk_id,
                        tenant_id=self.TENANT_ID,
                        document_id=d["doc_id"],
                        original_text=ch.original_text,
                        contextualized_text=ctx_text,
                        model_version=self.embedder.model_name,
                        standard_vector=sv,
                        contextual_vector=cv,
                    )
                    self.chunk_meta[ch.chunk_id] = {
                        "document_id": d["doc_id"],
                        "title": d["title"],
                        "section": ch.section_heading,
                        "page_number": ch.page_number,
                        "original_text": ch.original_text,
                        "generated_context": ctx_json.contextual_summary,
                        "contextualized_text": ctx_text,
                    }

            self.build_time_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self._initialized = True

    async def get_overview(self) -> dict[str, Any]:
        await self.ensure_initialized()
        report_path = self._find_file(_REPORT_CANDIDATES)
        benchmark = json.loads(report_path.read_text(encoding="utf-8")) if report_path else None
        return {
            "synthetic": True,
            "prebuilt_index": True,
            "dataset_version": self.dataset_version,
            "index_build_time_ms": self.build_time_ms,
            "indexed_chunks": len(self.chunk_meta),
            "label": "Immutable prebuilt synthetic dataset for demonstration only (zero private workspace data).",
            "sample_documents": self.sample_documents,
            "sample_queries": [
                "What is the maximum bearing temperature limit in the SOP and which alarm triggers after 120 seconds?",
                "How much cash and short-term equivalents did Apex Robotics hold at Q3 2026 quarter end?",
                "Compare bearing temperature limits between the current PUMP-104B SOP and the legacy 2024 manual",
                "ALM-309 cavitation alert mitigation procedure",
            ],
            "latest_benchmark": benchmark,
        }

    async def compare(
        self,
        query: str,
        top_k: int = 5,
        comparison_mode: str = "pipeline",
    ) -> dict[str, Any]:
        await self.ensure_initialized()
        bounded_q = query.strip()[:500]
        bounded_k = max(1, min(top_k, 5))
        candidate_pool = max(bounded_k * 3, 30)
        eff_mode = (
            comparison_mode
            if comparison_mode in {"contextual_only", "contextual_rerank", "pipeline"}
            else "pipeline"
        )
        pq = process_query(bounded_q)

        trad = await run_hybrid_retrieval(
            processed_query=pq,
            tenant_id=self.TENANT_ID,
            authorized_doc_ids=self.authorized_docs,
            index_manager=self.index_manager,
            embedding_provider=self.embedder,
            top_k=candidate_pool,
            mode="hybrid",
        )
        ctx = await run_hybrid_retrieval(
            processed_query=pq,
            tenant_id=self.TENANT_ID,
            authorized_doc_ids=self.authorized_docs,
            index_manager=self.index_manager,
            embedding_provider=self.embedder,
            top_k=candidate_pool,
            mode="contextual_hybrid",
        )

        trad_rr_ms = 0.0
        ctx_rr_ms = 0.0
        if eff_mode == "contextual_rerank":
            trad_inputs = [
                RerankInput(
                    candidate=c,
                    text=self.chunk_meta[c.chunk_id]["original_text"],
                    title=self.chunk_meta[c.chunk_id]["title"],
                    section=self.chunk_meta[c.chunk_id]["section"],
                )
                for c in trad.candidates
            ]
            trad_ranked, trad_rr_ms, _ = await rerank_candidates(
                query=bounded_q,
                inputs=trad_inputs,
                top_k=bounded_k,
                reranker=self.reranker,
                enable_mmr=True,
            )
            trad_mode_label = "hybrid+rerank"
        else:
            trad_ranked = trad.candidates[:bounded_k]
            trad_mode_label = "hybrid"

        if eff_mode == "contextual_only":
            ctx_ranked = ctx.candidates[:bounded_k]
            ctx_mode_label = "contextual_hybrid"
        else:
            ctx_inputs = [
                RerankInput(
                    candidate=c,
                    text=self.chunk_meta[c.chunk_id]["contextualized_text"],
                    title=self.chunk_meta[c.chunk_id]["title"],
                    section=self.chunk_meta[c.chunk_id]["section"],
                )
                for c in ctx.candidates
            ]
            ctx_ranked, ctx_rr_ms, _ = await rerank_candidates(
                query=bounded_q,
                inputs=ctx_inputs,
                top_k=bounded_k,
                reranker=self.reranker,
                enable_mmr=True,
            )
            ctx_mode_label = "contextual_hybrid+rerank"

        def _serialize(cands: list[Any]) -> list[dict[str, Any]]:
            return [
                {
                    "chunk_id": c.chunk_id,
                    **{k: v for k, v in self.chunk_meta[c.chunk_id].items() if k != "contextualized_text"},
                    "dense_rank": c.dense_rank,
                    "dense_score": c.dense_score,
                    "bm25_rank": c.bm25_rank,
                    "bm25_score": c.bm25_score,
                    "rrf_score": c.rrf_score,
                    "rerank_score": c.rerank_score,
                    "final_rank": c.final_rank,
                    "matched_terms": c.matched_terms,
                }
                for c in cands
            ]

        return {
            "synthetic": True,
            "prebuilt_index": True,
            "comparison_mode": eff_mode,
            "candidate_pool": candidate_pool,
            "query": bounded_q,
            "intent": pq.intent.value,
            "providers": {
                "embedding": self.embedder.model_name,
                "contextualizer": self.contextualizer.model_name,
                "reranker": self.reranker.model_name,
            },
            "traditional": {
                "mode": trad_mode_label,
                "reranked": eff_mode == "contextual_rerank",
                "stage_latencies_ms": {
                    **trad.stage_latencies_ms,
                    **({"rerank_ms": trad_rr_ms} if trad_rr_ms else {}),
                },
                "results": _serialize(trad_ranked),
            },
            "contextual": {
                "mode": ctx_mode_label,
                "reranked": eff_mode != "contextual_only",
                "stage_latencies_ms": {
                    **ctx.stage_latencies_ms,
                    **({"rerank_ms": ctx_rr_ms} if ctx_rr_ms else {}),
                },
                "results": _serialize(ctx_ranked),
            },
        }


_demo_service = PrebuiltDemoService()


def get_demo_service() -> PrebuiltDemoService:
    return _demo_service
