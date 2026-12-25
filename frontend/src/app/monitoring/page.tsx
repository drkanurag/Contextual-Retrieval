"use client";

import React from "react";
import { useQuery } from "@tanstack/react-query";
import { Activity, CheckCircle2, XCircle } from "lucide-react";
import { API_BASE, apiFetch } from "@/lib/api";

interface ReadyPayload {
  status: string;
  database: { ok: boolean; detail: string };
  embedding_provider?: { ok: boolean; detail: string };
  generation_provider?: { ok: boolean; detail: string };
}

export default function MonitoringPage() {
  const rootBase = API_BASE.replace(/\/api\/v1$/, "");
  const { data: ready, refetch } = useQuery({
    queryKey: ["health-ready"],
    queryFn: async () => {
      const r = await fetch(`${rootBase}/health/ready`);
      return (await r.json()) as ReadyPayload;
    },
    refetchInterval: 10000,
  });

  const { data: summary } = useQuery({
    queryKey: ["dashboard-summary"],
    queryFn: () =>
      apiFetch<{
        cache: { backend: string; entries?: number; hits: number; misses: number; hit_rate: number };
        indexes: Record<string, number>;
      }>("/dashboard/summary"),
    refetchInterval: 10000,
  });

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">System Monitoring</h1>
          <p className="text-sm text-[var(--text-muted)]">
            Live readiness probes, database status, index health, and cache efficiency metrics.
          </p>
        </div>
        <button onClick={() => refetch()} className="btn-secondary text-xs">Check Now</button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="card p-5 space-y-2">
          <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
            <span>Readiness</span>
            {ready?.status === "ready" ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-500" />
            ) : (
              <XCircle className="h-4 w-4 text-rose-500" />
            )}
          </div>
          <p className="text-2xl font-semibold uppercase">{ready?.status || "checking…"}</p>
          <p className="text-xs text-[var(--text-muted)]">DB: {ready?.database?.ok ? "Connected" : "Degraded"}</p>
        </div>

        <div className="card p-5 space-y-2">
          <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
            <span>Cache Hit Rate</span>
            <Activity className="h-4 w-4 text-brand-600" />
          </div>
          <p className="text-2xl font-semibold tabular-nums">
            {summary ? `${(summary.cache.hit_rate * 100).toFixed(1)}%` : "—"}
          </p>
          <p className="text-xs text-[var(--text-muted)]">
            {summary?.cache.hits ?? 0} hits / {summary?.cache.misses ?? 0} misses ({summary?.cache.backend || "memory"})
          </p>
        </div>

        <div className="card p-5 space-y-2">
          <div className="text-xs text-[var(--text-muted)]">Prometheus Scrape Endpoint</div>
          <p className="font-mono text-xs break-all">/metrics (admin JWT required)</p>
          <p className="text-xs text-[var(--text-muted)]">
            Exposes latency histograms, retrieval counts, ingestion failures, permission denials, and citation checks.
          </p>
        </div>
      </div>

      <section className="card p-5 space-y-3">
        <h2 className="text-sm font-semibold">Live Index Inventory</h2>
        <p className="text-xs text-[var(--text-muted)]">
          Authenticated tenant-scoped inventory sourced from <code>/dashboard/summary</code>.
        </p>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
          {Object.entries(summary?.indexes || {}).length > 0 ? (
            Object.entries(summary?.indexes || {}).map(([k, v]) => (
              <div key={k} className="p-3 rounded-lg bg-[var(--surface-subtle)] border border-[var(--border)]">
                <p className="text-[var(--text-muted)]">{k}</p>
                <p className="text-xl font-semibold font-mono tabular-nums mt-1">{v}</p>
              </div>
            ))
          ) : (
            <p className="col-span-full text-[var(--text-muted)]">Sign in to view tenant index inventory.</p>
          )}
        </div>
      </section>
    </div>
  );
}
