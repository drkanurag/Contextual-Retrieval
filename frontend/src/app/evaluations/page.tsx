"use client";

import React, { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend } from "recharts";
import { Download, Play, Loader2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import type { EvaluationRunRecord } from "@/lib/types";

export default function EvaluationsPage() {
  const qc = useQueryClient();
  const [running, setRunning] = useState(false);
  const [topK, setTopK] = useState(5);
  const [error, setError] = useState<string | null>(null);

  const { data: runs = [], isLoading } = useQuery({
    queryKey: ["evaluations"],
    queryFn: () => apiFetch<EvaluationRunRecord[]>("/evaluations"),
  });

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const activeRun = runs.find((r) => r.id === selectedId) || runs[0];
  const exps = activeRun?.experiments || activeRun?.report?.experiments || [];

  const handleRun = async () => {
    setRunning(true);
    setError(null);
    try {
      const created = await apiFetch<EvaluationRunRecord>("/evaluations", {
        method: "POST",
        body: JSON.stringify({ name: `Ablation A–G (top_k=${topK})`, top_k: topK }),
      });
      setSelectedId(created.id);
      qc.invalidateQueries({ queryKey: ["evaluations"] });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Evaluation failed.");
    } finally {
      setRunning(false);
    }
  };

  const exportJson = () => {
    if (!activeRun) return;
    const blob = new Blob([JSON.stringify(activeRun, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `evaluation-${activeRun.id.slice(0, 8)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Retrieval Evaluation & Ablations</h1>
          <p className="text-sm text-[var(--text-muted)]">
            Reproducible comparisons of configurations A–G on the reference dataset with 95% bootstrap CIs.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select value={topK} onChange={(e) => setTopK(Number(e.target.value))} className="input-base text-xs">
            <option value={3}>Top-K = 3</option>
            <option value={5}>Top-K = 5</option>
            <option value={10}>Top-K = 10</option>
          </select>
          <button onClick={handleRun} disabled={running} className="btn-primary inline-flex items-center gap-1.5 text-xs">
            {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            Run Ablation A–G
          </button>
          {activeRun && (
            <button onClick={exportJson} className="btn-secondary inline-flex items-center gap-1.5 text-xs">
              <Download className="h-3.5 w-3.5" /> Export JSON
            </button>
          )}
        </div>
      </div>

      {error && <div role="alert" className="card p-3 text-xs text-rose-600">{error}</div>}

      {isLoading ? (
        <div className="card p-8 text-center text-sm text-[var(--text-muted)]">Loading evaluation history…</div>
      ) : !activeRun ? (
        <div className="card p-10 text-center space-y-3">
          <p className="text-sm font-medium">No benchmark runs recorded yet.</p>
          <p className="text-xs text-[var(--text-muted)]">
            Click <strong>Run Ablation A–G</strong> to execute real retrieval, citation, and abstention measurements.
          </p>
        </div>
      ) : (
        <>
          <div className="card p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">
                {activeRun.name} <span className="font-mono text-xs text-[var(--text-muted)]">v{activeRun.dataset_version}</span>
              </h2>
              <select
                value={activeRun.id}
                onChange={(e) => setSelectedId(e.target.value)}
                className="input-base text-xs"
              >
                {runs.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name} — {new Date(r.created_at).toLocaleString()}
                  </option>
                ))}
              </select>
            </div>

            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={exps}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.25} />
                  <XAxis dataKey="code" />
                  <YAxis domain={[0, 1]} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="mrr" name="MRR" fill="#4f46e5" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="ndcg_at_k" name="NDCG@K" fill="#10b981" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="recall_at_k" name="Recall@K" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="card overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-[var(--surface-subtle)] text-[var(--text-muted)] uppercase">
                <tr>
                  <th className="px-4 py-3">Exp</th>
                  <th className="px-4 py-3">Configuration</th>
                  <th className="px-4 py-3">P@K</th>
                  <th className="px-4 py-3">R@K</th>
                  <th className="px-4 py-3">Hit@K</th>
                  <th className="px-4 py-3">MRR (95% CI)</th>
                  <th className="px-4 py-3">NDCG@K</th>
                  <th className="px-4 py-3">MAP</th>
                  <th className="px-4 py-3">P50 (ms)</th>
                  <th className="px-4 py-3">P95 (ms)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border)] font-mono tabular-nums">
                {exps.map((e) => (
                  <tr key={e.code}>
                    <td className="px-4 py-2.5 font-semibold">{e.code}</td>
                    <td className="px-4 py-2.5 font-sans">{e.label}</td>
                    <td className="px-4 py-2.5">{e.precision_at_k.toFixed(4)}</td>
                    <td className="px-4 py-2.5">{e.recall_at_k.toFixed(4)}</td>
                    <td className="px-4 py-2.5">{e.hit_rate_at_k.toFixed(4)}</td>
                    <td className="px-4 py-2.5">
                      {e.mrr.toFixed(4)}{" "}
                      <span className="text-[10px] text-[var(--text-muted)]">
                        [{e.mrr_ci95[0].toFixed(2)}, {e.mrr_ci95[1].toFixed(2)}]
                      </span>
                    </td>
                    <td className="px-4 py-2.5">{e.ndcg_at_k.toFixed(4)}</td>
                    <td className="px-4 py-2.5">{e.map.toFixed(4)}</td>
                    <td className="px-4 py-2.5">{e.latency_p50_ms.toFixed(2)}</td>
                    <td className="px-4 py-2.5">{e.latency_p95_ms.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
