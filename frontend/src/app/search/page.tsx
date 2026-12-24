"use client";

import React, { useState } from "react";
import Link from "next/link";
import { Search, Loader2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import type { SearchResponse } from "@/lib/types";

export default function SearchPage() {
  const [query, setQuery] = useState("ALM-309 cavitation alert mitigation");
  const [mode, setMode] = useState("contextual_hybrid");
  const [topK, setTopK] = useState(8);
  const [useReranker, setUseReranker] = useState(true);
  const [denseWeight, setDenseWeight] = useState(0.55);
  const [bm25Weight, setBm25Weight] = useState(0.45);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<SearchResponse | null>(null);

  const executeSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<SearchResponse>("/search", {
        method: "POST",
        body: JSON.stringify({
          query,
          mode,
          top_k: topK,
          use_reranker: useReranker,
          dense_weight: denseWeight,
          bm25_weight: bm25Weight,
        }),
      });
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Advanced Hybrid Search</h1>
        <p className="text-sm text-[var(--text-muted)]">
          Inspect Dense, Contextual BM25, Weighted RRF, and cross-scorer reranking traces on authorized documents.
        </p>
      </div>

      <form onSubmit={executeSearch} className="card p-5 space-y-4">
        <div className="flex flex-col sm:flex-row gap-2">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Enter exact ID, clause, or natural-language query…"
            className="input-base flex-1"
          />
          <button type="submit" disabled={loading} className="btn-primary inline-flex items-center justify-center gap-2">
            {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
            Search
          </button>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-5 gap-3 text-xs">
          <div>
            <label className="block text-[var(--text-muted)] mb-1">Mode</label>
            <select value={mode} onChange={(e) => setMode(e.target.value)} className="input-base w-full text-xs">
              <option value="contextual_hybrid">Contextual Hybrid</option>
              <option value="contextual_bm25">Contextual BM25</option>
              <option value="contextual_dense">Contextual Dense</option>
              <option value="hybrid">Traditional Hybrid</option>
              <option value="bm25">Standard BM25</option>
              <option value="dense">Traditional Dense</option>
            </select>
          </div>
          <div>
            <label className="block text-[var(--text-muted)] mb-1">Top-K</label>
            <input
              type="number"
              min={1}
              max={50}
              value={topK}
              onChange={(e) => setTopK(Number(e.target.value))}
              className="input-base w-full text-xs"
            />
          </div>
          <div>
            <label className="block text-[var(--text-muted)] mb-1">Dense Weight</label>
            <input
              type="number"
              step={0.05}
              min={0}
              max={5}
              value={denseWeight}
              onChange={(e) => setDenseWeight(Number(e.target.value))}
              className="input-base w-full text-xs"
            />
          </div>
          <div>
            <label className="block text-[var(--text-muted)] mb-1">BM25 Weight</label>
            <input
              type="number"
              step={0.05}
              min={0}
              max={5}
              value={bm25Weight}
              onChange={(e) => setBm25Weight(Number(e.target.value))}
              className="input-base w-full text-xs"
            />
          </div>
          <div className="flex items-end pb-2">
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={useReranker}
                onChange={(e) => setUseReranker(e.target.checked)}
              />
              <span>Rerank + MMR</span>
            </label>
          </div>
        </div>
      </form>

      {error && (
        <div role="alert" className="card p-4 text-sm text-rose-600 border-rose-500/30">
          {error}
        </div>
      )}

      {data && (
        <div className="space-y-4">
          <div className="card p-4 flex flex-wrap items-center gap-4 text-xs">
            <span>
              Intent: <strong className="font-mono">{data.intent}</strong>
            </span>
            <span>
              Authorized Docs: <strong>{data.total_authorized_documents}</strong>
            </span>
            <span>
              Latency: <strong className="tabular-nums">{data.latency_ms.toFixed(2)} ms</strong>
            </span>
            <span>
              Cache: <strong>{data.cache_hit ? "HIT" : "MISS"}</strong>
            </span>
            {data.exact_identifiers.length > 0 && (
              <span>
                IDs: <code className="font-mono">{data.exact_identifiers.join(", ")}</code>
              </span>
            )}
          </div>

          {data.results.length === 0 ? (
            <div className="card p-8 text-center text-sm text-[var(--text-muted)]">
              No authorized chunks matched this query.
            </div>
          ) : (
            <div className="space-y-3">
              {data.results.map((hit) => (
                <article key={hit.chunk_id} className="card p-5 space-y-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <Link
                        href={`/documents/${hit.document_id}`}
                        className="font-semibold text-sm hover:text-brand-600"
                      >
                        #{hit.final_rank} · {hit.title}
                      </Link>
                      <p className="text-xs text-[var(--text-muted)]">
                        Section: {hit.section} · Page {hit.page_number} · v{hit.document_version}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2 text-[11px] font-mono tabular-nums">
                      <span className="px-2 py-0.5 rounded bg-[var(--surface-subtle)]">
                        Dense: {hit.dense_score !== null ? `${hit.dense_score.toFixed(3)} (#${hit.dense_rank})` : "—"}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-[var(--surface-subtle)]">
                        BM25: {hit.bm25_score !== null ? `${hit.bm25_score.toFixed(3)} (#${hit.bm25_rank})` : "—"}
                      </span>
                      <span className="px-2 py-0.5 rounded bg-brand-600/10 text-brand-700 dark:text-brand-100">
                        RRF: {hit.rrf_score.toFixed(5)}
                      </span>
                      {hit.rerank_score !== null && (
                        <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
                          Rerank: {hit.rerank_score.toFixed(3)}
                        </span>
                      )}
                    </div>
                  </div>
                  <p className="text-sm leading-relaxed whitespace-pre-wrap">{hit.original_text}</p>
                  {hit.generated_context && (
                    <div className="p-2.5 rounded-lg bg-[var(--surface-subtle)] border border-[var(--border)] text-xs text-[var(--text-muted)]">
                      <span className="font-semibold text-[var(--text-secondary)]">
                        Generated Context (indexing aid only):{" "}
                      </span>
                      {hit.generated_context}
                    </div>
                  )}
                </article>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
