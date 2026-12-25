"use client";

import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Compass, Loader2, Search, Sparkles } from "lucide-react";

interface CompareHit {
  chunk_id: string;
  document_id: string;
  title: string;
  section: string;
  page_number: number;
  original_text: string;
  generated_context: string;
  dense_rank: number | null;
  dense_score: number | null;
  bm25_rank: number | null;
  bm25_score: number | null;
  rrf_score: number;
  rerank_score: number | null;
  final_rank: number;
  matched_terms: string[];
}

interface CompareResponse {
  synthetic: boolean;
  comparison_mode?: string;
  candidate_pool?: number;
  query: string;
  intent: string;
  providers: Record<string, string>;
  traditional: { mode: string; reranked?: boolean; stage_latencies_ms: Record<string, number>; results: CompareHit[] };
  contextual: { mode: string; reranked?: boolean; stage_latencies_ms: Record<string, number>; results: CompareHit[] };
}

type ComparisonMode = "pipeline" | "contextual_only" | "contextual_rerank";

type SelectedResult = {
  retrievalMode: "traditional" | "contextual";
  result: CompareHit;
};

export default function ContextExplorerPage() {
  const [query, setQuery] = useState(
    "How much cash and short-term equivalents did Apex Robotics hold at Q3 2026 quarter end?"
  );
  const [result, setResult] = useState<CompareResponse | null>(null);
  const [selected, setSelected] = useState<SelectedResult | null>(null);
  const [comparisonMode, setComparisonMode] = useState<ComparisonMode>("pipeline");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { data: overview } = useQuery({
    queryKey: ["public-demo-overview"],
    queryFn: async () => {
      const r = await fetch("/api/v1/demo/overview");
      if (!r.ok) return null;
      return (await r.json()) as { sample_queries: string[]; label: string };
    },
  });

  const runCompare = async (q: string, modeOverride?: ComparisonMode) => {
    if (!q.trim()) return;
    const effMode = modeOverride ?? comparisonMode;
    setLoading(true);
    setError(null);
    try {
      const r = await fetch(`/api/v1/demo/compare?comparison_mode=${encodeURIComponent(effMode)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: q, top_k: 4 }),
      });
      if (!r.ok) throw new Error(`Comparison request failed (${r.status})`);
      const data = (await r.json()) as CompareResponse;
      setResult(data);
      if (data.contextual.results[0]) {
        setSelected({ retrievalMode: "contextual", result: data.contextual.results[0] });
      } else if (data.traditional.results[0]) {
        setSelected({ retrievalMode: "traditional", result: data.traditional.results[0] });
      } else {
        setSelected(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to run comparison.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <div className="inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-0.5 rounded-full bg-cyan-500/10 text-cyan-800 dark:text-cyan-300 border border-cyan-500/20">
          <Compass className="h-3.5 w-3.5" aria-hidden="true" /> Isolated Public Demo · Synthetic Reference Corpus
        </div>
        <h1 className="text-2xl md:text-3xl font-semibold tracking-tight">Contextual Retrieval Explorer</h1>
        <p className="text-sm text-[var(--text-muted)] max-w-3xl">
          Live side-by-side comparison executed directly by the backend engine comparing <strong>Traditional Hybrid</strong> (standard original-chunk indexes) against <strong>Contextual Hybrid + Rerank</strong> (contextualized indexes). Zero pre-scripted rankings.
        </p>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          runCompare(query);
        }}
        className="card p-5 space-y-3"
      >
        <div className="flex flex-col sm:flex-row gap-2">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Comparison query"
            className="input-base flex-1"
            placeholder="Ask a question to compare Traditional vs Contextual Retrieval…"
          />
          <button type="submit" disabled={loading} className="btn-primary inline-flex items-center justify-center gap-2">
            {loading ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : <Search className="h-4 w-4" aria-hidden="true" />}
            Compare Live
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs" role="group" aria-label="Comparison mode">
          {(
            [
              ["pipeline", "End-to-End Pipeline (Hybrid vs Contextual + Rerank)"],
              ["contextual_only", "Controlled: Contextualization Only"],
              ["contextual_rerank", "Controlled: Both Reranked"],
            ] as const
          ).map(([val, label]) => (
            <button
              key={val}
              type="button"
              aria-pressed={comparisonMode === val}
              onClick={() => {
                setComparisonMode(val);
                if (result) runCompare(query, val);
              }}
              className={`px-2.5 py-1 rounded-full border transition-colors ${
                comparisonMode === val
                  ? "border-[var(--accent)] bg-[var(--accent)]/10 text-[var(--accent)] font-medium"
                  : "border-[var(--border)] text-[var(--text-secondary)] hover:border-[var(--accent)]"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        {overview?.sample_queries && (
          <div className="flex flex-wrap gap-2">
            {overview.sample_queries.map((sq) => (
              <button
                key={sq}
                type="button"
                onClick={() => {
                  setQuery(sq);
                  runCompare(sq);
                }}
                className="text-xs px-2.5 py-1 rounded-full border border-[var(--border)] hover:border-[var(--accent)] text-[var(--text-secondary)]"
              >
                {sq.slice(0, 58)}{sq.length > 58 ? "…" : ""}
              </button>
            ))}
          </div>
        )}
      </form>

      {error && (
        <div role="alert" className="card p-4 text-sm text-rose-600 dark:text-rose-400 border-rose-500/30">
          {error}
        </div>
      )}

      {result && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {/* Traditional */}
          <section aria-label="Traditional Hybrid results" className="lg:col-span-4 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold">Traditional Hybrid</h2>
              <span className="text-[11px] font-mono text-[var(--text-muted)]">standard index</span>
            </div>
            {result.traditional.results.map((h) => {
              const isSelected =
                selected?.retrievalMode === "traditional" && selected.result.chunk_id === h.chunk_id;
              return (
                <button
                  key={`t-${h.chunk_id}`}
                  type="button"
                  aria-pressed={isSelected}
                  onClick={() => setSelected({ retrievalMode: "traditional", result: h })}
                  className={`w-full text-left card interactive-card p-4 space-y-2 ${
                    isSelected ? "border-[var(--accent)] ring-1 ring-[var(--accent)]" : ""
                  }`}
                >
                  <div className="flex items-center justify-between text-xs gap-2">
                    <span className="font-semibold">#{h.final_rank} · {h.title}</span>
                    <span className="font-mono text-[11px] text-[var(--text-muted)] shrink-0">RRF {h.rrf_score.toFixed(4)}</span>
                  </div>
                  <p className="text-xs text-[var(--text-secondary)] line-clamp-3">{h.original_text}</p>
                </button>
              );
            })}
          </section>

          {/* Contextual */}
          <section aria-label="Contextual Hybrid + Rerank results" className="lg:col-span-4 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold inline-flex items-center gap-1.5">
                <Sparkles className="h-3.5 w-3.5 text-[var(--cyan)]" aria-hidden="true" /> Contextual Hybrid + Rerank
              </h2>
              <span className="text-[11px] font-mono text-[var(--text-muted)]">contextual index</span>
            </div>
            {result.contextual.results.map((h) => {
              const isSelected =
                selected?.retrievalMode === "contextual" && selected.result.chunk_id === h.chunk_id;
              return (
                <button
                  key={`c-${h.chunk_id}`}
                  type="button"
                  aria-pressed={isSelected}
                  onClick={() => setSelected({ retrievalMode: "contextual", result: h })}
                  className={`w-full text-left card interactive-card p-4 space-y-2 ${
                    isSelected ? "border-[var(--accent)] ring-1 ring-[var(--accent)]" : ""
                  }`}
                >
                  <div className="flex items-center justify-between text-xs gap-2">
                    <span className="font-semibold">#{h.final_rank} · {h.title}</span>
                    <span className="font-mono text-[11px] text-emerald-700 dark:text-emerald-300 shrink-0">
                      {h.rerank_score !== null ? `RR ${h.rerank_score.toFixed(3)}` : `RRF ${h.rrf_score.toFixed(4)}`}
                    </span>
                  </div>
                  <p className="text-xs text-[var(--text-secondary)] line-clamp-3">{h.original_text}</p>
                </button>
              );
            })}
          </section>

          {/* Why this result? */}
          <aside className="lg:col-span-4 card p-5 space-y-4 h-fit lg:sticky lg:top-20" aria-live="polite">
            <h2 className="text-sm font-semibold">Why this result?</h2>
            {!selected ? (
              <p className="text-xs text-[var(--text-muted)]">Select any candidate card to inspect scoring signals and contextual enrichment.</p>
            ) : (
              <div className="space-y-3 text-xs">
                <div>
                  <span className="inline-block mb-1.5 text-[10px] font-semibold uppercase tracking-wider px-2 py-0.5 rounded bg-[var(--surface-subtle)] border border-[var(--border)] text-[var(--text-secondary)]">
                    {selected.retrievalMode === "contextual"
                      ? "Contextual Hybrid + Rerank"
                      : "Traditional Hybrid"}{" "}
                    · Rank #{selected.result.final_rank}
                  </span>
                  <p className="font-semibold text-sm">{selected.result.title}</p>
                  <p className="text-[var(--text-muted)]">{selected.result.section} · Page {selected.result.page_number}</p>
                </div>
                <div className="grid grid-cols-2 gap-2 font-mono tabular-nums">
                  <div className="p-2 rounded bg-[var(--surface-subtle)]">Dense: {selected.result.dense_score !== null ? `${selected.result.dense_score.toFixed(3)} (#${selected.result.dense_rank})` : "—"}</div>
                  <div className="p-2 rounded bg-[var(--surface-subtle)]">BM25: {selected.result.bm25_score !== null ? `${selected.result.bm25_score.toFixed(2)} (#${selected.result.bm25_rank})` : "—"}</div>
                  <div className="p-2 rounded bg-[var(--surface-subtle)]">RRF: {selected.result.rrf_score.toFixed(5)}</div>
                  <div className="p-2 rounded bg-[var(--surface-subtle)]">Rerank: {selected.result.rerank_score !== null ? selected.result.rerank_score.toFixed(3) : "—"}</div>
                </div>
                {selected.result.matched_terms.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {selected.result.matched_terms.map((t) => (
                      <span key={t} className="px-2 py-0.5 rounded bg-[var(--accent)]/10 text-[var(--accent)] font-mono text-[10px]">
                        {t}
                      </span>
                    ))}
                  </div>
                )}
                <div className="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/20 space-y-1">
                  <p className="font-semibold text-emerald-800 dark:text-emerald-300">Generated Context (indexing aid)</p>
                  <p className="leading-relaxed">{selected.result.generated_context}</p>
                </div>
                <div className="p-3 rounded-lg bg-[var(--surface-subtle)] border border-[var(--border)] space-y-1">
                  <p className="font-semibold">Original Passage (verifiable evidence)</p>
                  <p className="leading-relaxed whitespace-pre-wrap">{selected.result.original_text}</p>
                </div>
              </div>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
