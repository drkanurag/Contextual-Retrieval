"use client";

import React from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowRight,
  BarChart3,
  CheckCircle2,
  Compass,
  FileSearch,
  GitMerge,
  Lock,
  ShieldCheck,
  Sparkles,
  Sun,
  Moon,
} from "lucide-react";
import { useAuth, useTheme } from "@/components/Providers";
import type { EvaluationExperiment } from "@/lib/types";

interface DemoOverview {
  synthetic: boolean;
  label: string;
  sample_documents: Array<{ doc_id: string; title: string }>;
  latest_benchmark: {
    dataset_name?: string;
    dataset_version?: string;
    corpus_doc_count: number;
    total_chunks_indexed: number;
    disclosure: string;
    experiments: EvaluationExperiment[];
  } | null;
}

export default function LandingPage() {
  const { user } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const { data: overview } = useQuery({
    queryKey: ["public-demo-overview"],
    queryFn: async () => {
      const r = await fetch("/api/v1/demo/overview");
      if (!r.ok) return null;
      return (await r.json()) as DemoOverview;
    },
  });

  const exps = overview?.latest_benchmark?.experiments || [];

  return (
    <div className="min-h-screen bg-[var(--surface)] text-[var(--text-primary)]">
      {/* Top Navigation */}
      <header className="sticky top-0 z-30 border-b border-[var(--border)] bg-[var(--surface-elevated)]/90 backdrop-blur">
        <div className="max-w-6xl mx-auto h-16 px-4 md:px-6 flex items-center justify-between gap-4">
          <Link href="/" className="flex items-center gap-2.5 font-semibold text-sm tracking-tight">
            <span className="h-8 w-8 rounded-lg bg-[var(--accent)] text-white flex items-center justify-center">
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            </span>
            <span>ContextualRAG</span>
          </Link>
          <nav className="hidden md:flex items-center gap-6 text-sm text-[var(--text-secondary)]">
            <Link href="/explorer" className="hover:text-[var(--text-primary)]">Context Explorer</Link>
            <a href="#how-it-works" className="hover:text-[var(--text-primary)]">Architecture</a>
            <a href="#benchmarks" className="hover:text-[var(--text-primary)]">Benchmarks</a>
          </nav>
          <div className="flex items-center gap-2">
            <button onClick={toggleTheme} aria-label="Toggle color theme" className="btn-secondary py-1.5 px-2.5">
              {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
            <Link href={user ? "/workspace" : "/login"} className="btn-primary text-xs py-2">
              {user ? "Open Workspace" : "Sign In"}
            </Link>
          </div>
        </div>
      </header>

      <main className="max-w-6xl mx-auto px-4 md:px-6">
        {/* Hero */}
        <section className="py-16 md:py-24 grid grid-cols-1 lg:grid-cols-12 gap-10 items-center reveal-up">
          <div className="lg:col-span-7 space-y-6">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-[var(--border)] bg-[var(--surface-elevated)] text-xs font-medium text-[var(--text-secondary)]">
              <Sparkles className="h-3.5 w-3.5 text-[var(--cyan)]" aria-hidden="true" />
              Evidence-First Contextual Retrieval Architecture
            </div>
            <h1 className="text-4xl md:text-5xl font-semibold tracking-tight leading-[1.1]">
              Answers that understand the context, not just the keywords.
            </h1>
            <p className="text-base md:text-lg text-[var(--text-secondary)] max-w-2xl leading-relaxed">
              Standard RAG embeds isolated chunks and forgets the document they came from. ContextualRAG situates every passage before indexing, enforces pre-retrieval permissions, fuses semantic and Contextual BM25 search, and verifies verbatim citations.
            </p>
            <div className="flex flex-wrap gap-3">
              <Link href="/explorer" className="btn-primary inline-flex items-center gap-2 px-5 py-2.5">
                Explore the platform <ArrowRight className="h-4 w-4" />
              </Link>
              <a href="#benchmarks" className="btn-secondary inline-flex items-center gap-2 px-5 py-2.5">
                <BarChart3 className="h-4 w-4" /> View retrieval benchmarks
              </a>
            </div>
          </div>

          {/* Context-loss visual comparison */}
          <div className="lg:col-span-5 space-y-3">
            <div className="card p-5 space-y-2 border-rose-500/20">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-rose-600 dark:text-rose-400">
                Traditional Chunk (Context Lost)
              </p>
              <p className="text-sm font-mono bg-[var(--surface-subtle)] p-3 rounded-lg text-[var(--text-secondary)]">
                &ldquo;It held USD 54.0 million in cash and short-term equivalents at quarter end.&rdquo;
              </p>
              <p className="text-xs text-[var(--text-muted)]">
                Missing company name, quarter, fiscal year, and document origin.
              </p>
            </div>
            <div className="card p-5 space-y-2 border-emerald-500/30 shadow-sm">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-emerald-700 dark:text-emerald-400">
                Contextualized Chunk (Indexing Aid + Original Text)
              </p>
              <div className="text-xs bg-emerald-500/10 border border-emerald-500/20 p-2.5 rounded-lg text-[var(--text-primary)]">
                From document &lsquo;Apex Robotics Q3 2026 Financial Summary&rsquo;, section &lsquo;Liquidity Notes&rsquo; (page 1). Period: Q3 2026.
              </div>
              <p className="text-sm font-mono bg-[var(--surface-subtle)] p-3 rounded-lg text-[var(--text-secondary)]">
                &ldquo;It held USD 54.0 million in cash and short-term equivalents at quarter end.&rdquo;
              </p>
              <p className="text-xs text-[var(--text-muted)]">
                Enriched context aids retrieval; only the verbatim original excerpt is cited.
              </p>
            </div>
          </div>
        </section>

        {/* Architecture Workflow */}
        <section id="how-it-works" className="py-12 border-t border-[var(--border)] space-y-6">
          <div className="max-w-2xl">
            <h2 className="text-2xl font-semibold tracking-tight">Built for trustworthy retrieval</h2>
            <p className="text-sm text-[var(--text-muted)] mt-1">
              Every stage is independently instrumented, versioned, and fail-closed on authorization.
            </p>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {[
              {
                icon: FileSearch,
                title: "Document-Aware Contextualization",
                body: "Enriches chunks with document title, section path, neighboring passages, acronyms, and identifiers while keeping generated context separate from cited evidence.",
              },
              {
                icon: GitMerge,
                title: "Explicit Hybrid Search + RRF",
                body: "Routes standard and contextual modes to strictly separated dense and BM25 indexes, fused with Weighted Reciprocal Rank Fusion and MMR reranking.",
              },
              {
                icon: Lock,
                title: "Pre-Retrieval Authorization & Exact Citations",
                body: "Enforces tenant and document-level ACLs before retrieval, redacts revoked historical answers, and verifies verbatim citation substrings before returning verified status.",
              },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <article key={item.title} className="card interactive-card p-6 space-y-3">
                  <div className="h-9 w-9 rounded-lg bg-[var(--accent)]/10 text-[var(--accent)] flex items-center justify-center">
                    <Icon className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <h3 className="font-semibold text-sm">{item.title}</h3>
                  <p className="text-xs text-[var(--text-secondary)] leading-relaxed">{item.body}</p>
                </article>
              );
            })}
          </div>
        </section>

        {/* Verified Benchmark Snapshot */}
        <section id="benchmarks" className="py-12 border-t border-[var(--border)] space-y-5">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <h2 className="text-2xl font-semibold tracking-tight">Reference Benchmark Snapshot</h2>
              <p className="text-xs text-[var(--text-muted)] mt-1 max-w-2xl">
                {overview?.latest_benchmark?.disclosure ||
                  "Recorded locally on the synthetic reference corpus using zero-API deterministic providers. Not a claim of general production accuracy."}
              </p>
            </div>
            <Link href="/explorer" className="btn-secondary text-xs inline-flex items-center gap-1.5">
              <Compass className="h-3.5 w-3.5" /> Try live comparison
            </Link>
          </div>

          {exps.length > 0 ? (
            <div
              className="card overflow-x-auto focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2"
              tabIndex={0}
              role="region"
              aria-label="Retrieval benchmark comparison results"
            >
              <table className="w-full text-xs text-left">
                <caption className="sr-only">Retrieval benchmark comparison results</caption>
                <thead className="bg-[var(--surface-subtle)] text-[var(--text-muted)] uppercase">
                  <tr>
                    <th className="px-4 py-3">Exp</th>
                    <th className="px-4 py-3">Configuration</th>
                    <th className="px-4 py-3">Recall@5</th>
                    <th className="px-4 py-3">MRR (95% CI)</th>
                    <th className="px-4 py-3">NDCG@5</th>
                    <th className="px-4 py-3">P95 Latency</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border)] font-mono tabular-nums">
                  {exps.map((e) => (
                    <tr key={e.code}>
                      <td className="px-4 py-2.5 font-semibold">{e.code}</td>
                      <td className="px-4 py-2.5 font-sans">{e.label}</td>
                      <td className="px-4 py-2.5">{e.recall_at_k.toFixed(4)}</td>
                      <td className="px-4 py-2.5">
                        {e.mrr.toFixed(4)}{" "}
                        <span className="text-[10px] text-[var(--text-muted)]">
                          [{e.mrr_ci95[0].toFixed(2)}, {e.mrr_ci95[1].toFixed(2)}]
                        </span>
                      </td>
                      <td className="px-4 py-2.5">{e.ndcg_at_k.toFixed(4)}</td>
                      <td className="px-4 py-2.5">{e.latency_p95_ms.toFixed(2)} ms</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="card p-6 text-xs text-[var(--text-muted)]">Not measured yet — run the backend benchmark script to populate live figures.</div>
          )}

          <div className="flex flex-wrap items-center gap-4 text-xs text-[var(--text-muted)]">
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="h-3.5 w-3.5 text-[var(--emerald)]" /> Synthetic benchmark disclosed
            </span>
            <span className="inline-flex items-center gap-1.5">
              <CheckCircle2 className="h-3.5 w-3.5 text-[var(--emerald)]" /> No fabricated customers, accuracy, or funding claims
            </span>
          </div>
        </section>
      </main>

      <footer className="border-t border-[var(--border)] py-8 mt-8 text-center text-xs text-[var(--text-muted)]">
        Contextual Retrieval AI Platform · Modular RAG Research & Enterprise Intelligence
      </footer>
    </div>
  );
}
