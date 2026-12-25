"use client";

import React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, RefreshCw, XCircle } from "lucide-react";
import { apiFetch } from "@/lib/api";
import type { JobSummary } from "@/lib/types";
import { StatusBadge } from "@/components/StatusBadge";
import { useAuth } from "@/components/Providers";

interface FailureItem {
  id: string;
  job_id: string;
  document_id: string;
  stage: string;
  error_type: string;
  error_detail: string;
  retryable: boolean;
  quarantined: boolean;
  created_at: string;
}

export default function PipelinePage() {
  const { user } = useAuth();
  const qc = useQueryClient();

  const { data: jobs = [], isLoading, refetch } = useQuery({
    queryKey: ["jobs", user?.id],
    queryFn: () => apiFetch<JobSummary[]>("/jobs"),
    enabled: Boolean(user),
    // Adaptive polling: poll ONLY when at least one authorized job is actively processing
    refetchInterval: (query) => {
      const list = query.state.data || [];
      const hasActive = list.some((j) => !["READY", "FAILED", "CANCELLED"].includes(j.status));
      return hasActive ? 3000 : false;
    },
    refetchIntervalInBackground: false,
  });

  const { data: failures = [] } = useQuery({
    queryKey: ["job-failures", user?.id],
    queryFn: () => apiFetch<FailureItem[]>("/jobs-failures"),
    enabled: Boolean(user),
  });

  const cancelJob = async (id: string) => {
    await apiFetch(`/jobs/${id}/cancel`, { method: "POST" });
    qc.invalidateQueries({ queryKey: ["jobs", user?.id] });
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Ingestion Pipeline Monitor</h1>
          <p className="text-sm text-[var(--text-muted)]">
            Adaptive monitoring scoped to your authorized documents. Polling stops automatically when idle.
          </p>
        </div>
        <button onClick={() => refetch()} className="btn-secondary inline-flex items-center gap-1.5 text-xs">
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      <section
        className="card overflow-x-auto focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2"
        tabIndex={0}
        role="region"
        aria-label="Ingestion jobs table"
      >
        {isLoading ? (
          <div className="p-8 text-center text-sm text-[var(--text-muted)]">Loading jobs…</div>
        ) : jobs.length === 0 ? (
          <div className="p-8 text-center text-sm text-[var(--text-muted)]">No authorized ingestion jobs recorded.</div>
        ) : (
          <table className="w-full text-xs text-left">
            <caption className="sr-only">Authorized ingestion jobs and stage progress</caption>
            <thead className="bg-[var(--surface-subtle)] text-[var(--text-muted)] uppercase">
              <tr>
                <th className="px-4 py-3">Job / Document</th>
                <th className="px-4 py-3">Stage</th>
                <th className="px-4 py-3">Progress</th>
                <th className="px-4 py-3">Attempts</th>
                <th className="px-4 py-3">Stage Timings (ms)</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {jobs.map((j) => {
                const active = !["READY", "FAILED", "CANCELLED"].includes(j.status);
                return (
                  <tr key={j.id}>
                    <td className="px-4 py-3 font-mono">
                      <div>{j.id.slice(0, 10)}…</div>
                      <div className="text-[11px] text-[var(--text-muted)]">{j.document_id}</div>
                    </td>
                    <td className="px-4 py-3"><StatusBadge status={j.status} /></td>
                    <td className="px-4 py-3 w-40">
                      <div className="h-2 rounded-full bg-[var(--surface-subtle)] overflow-hidden">
                        <div className="h-full bg-[var(--accent)] transition-all" style={{ width: `${Math.round(j.stage_progress * 100)}%` }} />
                      </div>
                      <span className="text-[10px] text-[var(--text-muted)] tabular-nums">{Math.round(j.stage_progress * 100)}%</span>
                    </td>
                    <td className="px-4 py-3 tabular-nums">{j.attempts}/{j.max_attempts}</td>
                    <td className="px-4 py-3 font-mono text-[10px] text-[var(--text-muted)]">
                      {Object.entries(j.stage_timings || {}).map(([k, v]) => `${k.replace(/_ms$/, "")}:${v.toFixed(1)}`).join(" · ") || "—"}
                    </td>
                    <td className="px-4 py-3 text-right">
                      {active ? (
                        <button onClick={() => cancelJob(j.id)} className="text-rose-600 hover:underline inline-flex items-center gap-1">
                          <XCircle className="h-3.5 w-3.5" /> Cancel
                        </button>
                      ) : (
                        <span className="text-[var(--text-muted)]">—</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>

      <section className="card p-5 space-y-3">
        <h2 className="text-sm font-semibold flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 text-orange-500" />
          Authorized Dead-Letter Queue / Failures ({failures.length})
        </h2>
        {failures.length === 0 ? (
          <p className="text-xs text-[var(--text-muted)]">No quarantined or failed ingestion events.</p>
        ) : (
          <div className="space-y-2">
            {failures.map((f) => (
              <div key={f.id} className="p-3 rounded-lg bg-rose-500/10 border border-rose-500/20 text-xs">
                <div className="font-semibold">
                  {f.stage} · {f.error_type} {f.quarantined ? "(QUARANTINED)" : ""}
                </div>
                <p className="text-[var(--text-secondary)] mt-0.5">{f.error_detail}</p>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
