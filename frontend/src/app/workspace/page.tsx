"use client";

import React from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowRight,
  BarChart3,
  Cpu,
  Database,
  FileText,
  Layers,
  MessageSquare,
  Compass,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/components/Providers";

interface DashboardSummary {
  authorized_documents: number;
  ready_documents: number;
  indexed_chunks: number;
  conversations: number;
  evaluation_runs: number;
  feedback_items: number;
  ingestion_jobs: number;
  cache: { backend: string; entries?: number; hit_rate: number; hits: number; misses: number; scoped?: boolean };
  indexes: Record<string, number>;
  providers: Record<string, string>;
  feature_flags: Record<string, boolean>;
}

export default function WorkspaceDashboardPage() {
  const { user } = useAuth();
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ["dashboard-summary", user?.id],
    queryFn: () => apiFetch<DashboardSummary>("/dashboard/summary"),
    enabled: Boolean(user),
  });

  if (isLoading) {
    return (
      <div className="space-y-4">
        <div className="h-8 w-64 bg-[var(--surface-subtle)] rounded animate-pulse" />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-28 card animate-pulse" />
          ))}
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="card p-6 space-y-3">
        <p className="text-sm text-rose-600">Failed to load workspace summary.</p>
        <button onClick={() => refetch()} className="btn-secondary">Retry</button>
      </div>
    );
  }

  const stats = [
    { label: "Ready Documents", value: data.ready_documents, sub: `${data.authorized_documents} authorized`, icon: FileText },
    { label: "Indexed Chunks", value: data.indexed_chunks, sub: "Active revisions only", icon: Layers },
    { label: "Your Conversations", value: data.conversations, sub: `${data.feedback_items} feedback items`, icon: MessageSquare },
    {
      label: "Evaluation Runs",
      value: data.evaluation_runs,
      sub: data.cache.scoped ? "Scoped stats active" : `Cache hit ${(data.cache.hit_rate * 100).toFixed(1)}%`,
      icon: BarChart3,
    },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Workspace Overview</h1>
          <p className="text-sm text-[var(--text-muted)]">
            Pre-retrieval authorized Contextual RAG workbench.
          </p>
        </div>
        <div className="flex gap-2">
          <Link href="/chat" className="btn-primary inline-flex items-center gap-1.5">
            Ask Research Question <ArrowRight className="h-4 w-4" />
          </Link>
          <Link href="/documents" className="btn-secondary">Upload Documents</Link>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {stats.map((st) => {
          const Icon = st.icon;
          return (
            <div key={st.label} className="card interactive-card p-5 space-y-2">
              <div className="flex items-center justify-between text-[var(--text-muted)]">
                <span className="text-xs font-medium">{st.label}</span>
                <Icon className="h-4 w-4" aria-hidden="true" />
              </div>
              <p className="text-3xl font-semibold tracking-tight tabular-nums">{st.value}</p>
              <p className="text-xs text-[var(--text-muted)]">{st.sub}</p>
            </div>
          );
        })}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <section className="card p-5 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Cpu className="h-4 w-4 text-[var(--accent)]" /> Configured Provider Stack
          </div>
          <dl className="divide-y divide-[var(--border)] text-sm">
            {Object.entries(data.providers).map(([k, v]) => (
              <div key={k} className="py-2 flex items-center justify-between gap-4">
                <dt className="capitalize text-[var(--text-muted)]">{k}</dt>
                <dd className="font-mono text-xs text-right truncate">{v}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section className="card p-5 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <Database className="h-4 w-4 text-[var(--accent)]" /> Indexes & Feature Flags
          </div>
          <div className="grid grid-cols-2 gap-2 text-xs">
            {Object.entries(data.indexes).map(([k, v]) => (
              <div key={k} className="p-2.5 rounded-lg bg-[var(--surface-subtle)] flex justify-between">
                <span className="text-[var(--text-muted)] truncate">{k.replace(/_chunks$/, "")}</span>
                <span className="font-mono font-semibold tabular-nums">{v}</span>
              </div>
            ))}
          </div>
          <div className="pt-2 flex flex-wrap gap-2">
            {Object.entries(data.feature_flags).map(([k, enabled]) => (
              <span
                key={k}
                className={`text-[11px] px-2 py-0.5 rounded-full border ${
                  enabled
                    ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/25"
                    : "bg-slate-500/10 text-[var(--text-muted)] border-[var(--border)]"
                }`}
              >
                {k.replace(/_/g, " ")}: {enabled ? "on" : "off"}
              </span>
            ))}
          </div>
        </section>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <Link href="/explorer" className="card interactive-card p-5 space-y-1.5">
          <Compass className="h-5 w-5 text-[var(--cyan)]" />
          <h2 className="font-semibold text-sm">Context Retrieval Explorer</h2>
          <p className="text-xs text-[var(--text-muted)]">Compare Traditional vs Contextual rankings live.</p>
        </Link>
        <Link href="/evaluations" className="card interactive-card p-5 space-y-1.5">
          <BarChart3 className="h-5 w-5 text-[var(--accent)]" />
          <h2 className="font-semibold text-sm">Run A–G Ablations</h2>
          <p className="text-xs text-[var(--text-muted)]">Measure P@K, Recall@K, MRR, NDCG, MAP, and latency.</p>
        </Link>
        <Link href="/pipeline" className="card interactive-card p-5 space-y-1.5">
          <Layers className="h-5 w-5 text-[var(--emerald)]" />
          <h2 className="font-semibold text-sm">Monitor Ingestion</h2>
          <p className="text-xs text-[var(--text-muted)]">Adaptive live stage tracking and DLQ failures.</p>
        </Link>
      </div>
    </div>
  );
}
