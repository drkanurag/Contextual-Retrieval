"use client";

import React, { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Database, ShieldAlert, Trash2 } from "lucide-react";
import { apiFetch } from "@/lib/api";

interface AdminOverview {
  models: Array<{ id: string; component: string; provider: string; model_name: string; version_tag: string; is_active: boolean }>;
  prompts: Array<{ id: string; name: string; version_tag: string; purpose: string; is_active: boolean }>;
  users: Array<{ id: string; email: string; full_name: string; role: string; is_active: boolean }>;
  audit_logs: Array<{ id: string; action: string; resource_type: string; resource_id: string; outcome: string; correlation_id: string; created_at: string }>;
}

export default function AdminPage() {
  const [template, setTemplate] = useState("alarm_summary_by_priority");
  const [assetCode, setAssetCode] = useState("");
  const [sqlResult, setSqlResult] = useState<Record<string, unknown> | null>(null);
  const [cacheMsg, setCacheMsg] = useState<string | null>(null);

  const { data, error } = useQuery({
    queryKey: ["admin-overview"],
    queryFn: () => apiFetch<AdminOverview>("/admin/overview"),
  });

  const runSql = async () => {
    const res = await apiFetch<Record<string, unknown>>("/structured/query", {
      method: "POST",
      body: JSON.stringify({ template, asset_code: assetCode || null }),
    });
    setSqlResult(res);
  };

  const clearCache = async () => {
    const res = await apiFetch<{ cleared_entries: number }>("/admin/cache/clear", { method: "POST" });
    setCacheMsg(`Cleared ${res.cleared_entries} tenant cache entries.`);
  };

  if (error) {
    return (
      <div className="card p-6 flex items-center gap-3 text-sm text-rose-600">
        <ShieldAlert className="h-5 w-5" />
        Administrator privileges are required to view registries and audit logs.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Admin, Registries & Structured SQL</h1>
          <p className="text-sm text-[var(--text-muted)]">
            Manage model/prompt registries, tenant cache, audit logs, and allowlisted deterministic SQL analytics.
          </p>
        </div>
        <button onClick={clearCache} className="btn-secondary inline-flex items-center gap-1.5 text-xs">
          <Trash2 className="h-3.5 w-3.5" /> Clear Tenant Cache
        </button>
      </div>

      {cacheMsg && <div className="card p-3 text-xs text-emerald-700 dark:text-emerald-300">{cacheMsg}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <section className="card p-5 space-y-3">
          <h2 className="text-sm font-semibold">Model Registry</h2>
          <div className="divide-y divide-[var(--border)] text-xs">
            {(data?.models || []).map((m) => (
              <div key={m.id} className="py-2 flex justify-between gap-2">
                <span className="capitalize font-medium">{m.component}</span>
                <span className="font-mono text-[var(--text-muted)]">
                  {m.provider} · {m.model_name} ({m.version_tag})
                </span>
              </div>
            ))}
          </div>
        </section>

        <section className="card p-5 space-y-3">
          <h2 className="text-sm font-semibold">Prompt Registry</h2>
          <div className="divide-y divide-[var(--border)] text-xs">
            {(data?.prompts || []).map((p) => (
              <div key={p.id} className="py-2 flex justify-between gap-2">
                <span className="font-medium">{p.name}</span>
                <span className="font-mono text-[var(--text-muted)]">
                  {p.purpose} · {p.version_tag}
                </span>
              </div>
            ))}
          </div>
        </section>
      </div>

      {/* Deterministic Structured SQL / Industrial Intelligence Console */}
      <section className="card p-5 space-y-3">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <Database className="h-4 w-4 text-brand-600" />
          Allowlisted Read-Only Structured SQL (Industrial Intelligence Module)
        </div>
        <div className="flex flex-wrap gap-2">
          <select value={template} onChange={(e) => setTemplate(e.target.value)} className="input-base text-xs">
            <option value="alarm_summary_by_priority">alarm_summary_by_priority</option>
            <option value="chattering_alarms">chattering_alarms</option>
            <option value="alarms_by_asset">alarms_by_asset</option>
            <option value="asset_hierarchy">asset_hierarchy</option>
            <option value="maintenance_history">maintenance_history</option>
          </select>
          <input
            type="text"
            value={assetCode}
            onChange={(e) => setAssetCode(e.target.value)}
            placeholder="Optional asset_code (e.g. PUMP-104B)"
            className="input-base text-xs"
          />
          <button onClick={runSql} className="btn-primary text-xs">Execute Deterministic Query</button>
        </div>
        {sqlResult && (
          <pre
            className="p-3 rounded-lg bg-[var(--surface-subtle)] border border-[var(--border)] text-[11px] font-mono overflow-x-auto focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2"
            tabIndex={0}
            role="region"
            aria-label="Administrative SQL result"
          >
            {JSON.stringify(sqlResult, null, 2)}
          </pre>
        )}
      </section>

      <section className="card p-5 space-y-3">
        <h2 className="text-sm font-semibold">Audit Trail (Recent 50 Events)</h2>
        <div
          className="overflow-x-auto focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2"
          tabIndex={0}
          role="region"
          aria-label="Audit trail table"
        >
          <table className="w-full text-xs text-left">
            <caption className="sr-only">Recent administrative audit trail</caption>
            <thead className="text-[var(--text-muted)] border-b border-[var(--border)]">
              <tr>
                <th className="py-2 pr-3">Action</th>
                <th className="py-2 pr-3">Resource</th>
                <th className="py-2 pr-3">Outcome</th>
                <th className="py-2 pr-3">Correlation ID</th>
                <th className="py-2">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)] font-mono">
              {(data?.audit_logs || []).map((a) => (
                <tr key={a.id}>
                  <td className="py-2 pr-3">{a.action}</td>
                  <td className="py-2 pr-3">{a.resource_type}:{a.resource_id.slice(0, 12)}</td>
                  <td className="py-2 pr-3">{a.outcome}</td>
                  <td className="py-2 pr-3">{a.correlation_id}</td>
                  <td className="py-2 font-sans text-[var(--text-muted)]">{new Date(a.created_at).toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
