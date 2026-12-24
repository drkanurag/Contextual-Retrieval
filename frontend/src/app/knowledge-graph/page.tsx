"use client";

import React, { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { GitBranch } from "lucide-react";
import { apiFetch } from "@/lib/api";

interface KGNode {
  id: string;
  name: string;
  entity_type: string;
  source_doc_count: number;
}
interface KGEdge {
  id: string;
  source: string;
  target: string;
  relation_type: string;
  document_id: string;
  evidence_excerpt: string;
  verified: boolean;
}

export default function KnowledgeGraphPage() {
  const [seed, setSeed] = useState("");
  const [maxHops, setMaxHops] = useState(2);

  const { data, isLoading, error } = useQuery({
    queryKey: ["kg", seed, maxHops],
    queryFn: () =>
      apiFetch<{ nodes: KGNode[]; edges: KGEdge[]; note: string }>(
        `/knowledge-graph?max_hops=${maxHops}${seed ? `&seed=${encodeURIComponent(seed)}` : ""}`
      ),
  });

  const positioned = useMemo(() => {
    const nodes = data?.nodes || [];
    const cx = 360;
    const cy = 220;
    const r = 165;
    return nodes.map((n, i) => {
      const angle = (2 * Math.PI * i) / Math.max(nodes.length, 1);
      return {
        ...n,
        x: nodes.length === 1 ? cx : cx + r * Math.cos(angle),
        y: nodes.length === 1 ? cy : cy + r * Math.sin(angle),
      };
    });
  }, [data]);

  const posMap = useMemo(() => new Map(positioned.map((n) => [n.id, n])), [positioned]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Knowledge Graph Explorer</h1>
        <p className="text-sm text-[var(--text-muted)]">
          Tenant-isolated entity & relation subgraph with BFS multi-hop filtering and source provenance.
        </p>
      </div>

      <div className="card p-4 flex flex-wrap items-center gap-3">
        <input
          type="text"
          value={seed}
          onChange={(e) => setSeed(e.target.value)}
          placeholder="Optional seed entity (e.g., PUMP-104B, VLV-210)…"
          className="input-base flex-1 min-w-[220px]"
        />
        <label className="text-xs flex items-center gap-2">
          Max Hops
          <select value={maxHops} onChange={(e) => setMaxHops(Number(e.target.value))} className="input-base text-xs">
            <option value={1}>1</option>
            <option value={2}>2</option>
            <option value={3}>3</option>
          </select>
        </label>
      </div>

      {error && (
        <div className="card p-4 text-sm text-rose-600">
          Knowledge Graph unavailable or disabled by feature flag.
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <section className="lg:col-span-2 card p-4">
          {isLoading ? (
            <div className="h-[440px] flex items-center justify-center text-sm text-[var(--text-muted)]">
              Loading graph…
            </div>
          ) : positioned.length === 0 ? (
            <div className="h-[440px] flex flex-col items-center justify-center text-sm text-[var(--text-muted)] gap-2">
              <GitBranch className="h-6 w-6 opacity-60" />
              <span>No authorized entities matched this traversal.</span>
            </div>
          ) : (
            <svg viewBox="0 0 720 440" className="w-full h-[440px]" role="img" aria-label="Knowledge graph visualization">
              {(data?.edges || []).map((e) => {
                const src = posMap.get(e.source);
                const dst = posMap.get(e.target);
                if (!src || !dst) return null;
                return (
                  <g key={e.id}>
                    <line
                      x1={src.x}
                      y1={src.y}
                      x2={dst.x}
                      y2={dst.y}
                      stroke="currentColor"
                      strokeOpacity={0.35}
                      strokeWidth={1.5}
                    />
                    <text
                      x={(src.x + dst.x) / 2}
                      y={(src.y + dst.y) / 2 - 4}
                      fontSize={9}
                      fill="currentColor"
                      opacity={0.75}
                      textAnchor="middle"
                    >
                      {e.relation_type}
                    </text>
                  </g>
                );
              })}
              {positioned.map((n) => (
                <g key={n.id} transform={`translate(${n.x},${n.y})`}>
                  <circle
                    r={22}
                    fill={
                      n.entity_type === "alarm_or_incident"
                        ? "#e11d48"
                        : n.entity_type === "document_ref"
                        ? "#059669"
                        : "#4f46e5"
                    }
                    fillOpacity={0.9}
                  />
                  <text y={34} fontSize={10} fontWeight={600} fill="currentColor" textAnchor="middle">
                    {n.name}
                  </text>
                </g>
              ))}
            </svg>
          )}
        </section>

        <section className="card p-4 space-y-3 overflow-y-auto max-h-[472px]">
          <h2 className="text-sm font-semibold">Extracted Relations ({data?.edges.length ?? 0})</h2>
          <p className="text-[11px] text-[var(--text-muted)]">{data?.note}</p>
          <div className="space-y-2">
            {(data?.edges || []).map((e) => (
              <div key={e.id} className="p-2.5 rounded-lg bg-[var(--surface-subtle)] border border-[var(--border)] text-xs space-y-1">
                <div className="font-mono font-semibold text-[11px]">
                  {posMap.get(e.source)?.name || "?"} → {e.relation_type} → {posMap.get(e.target)?.name || "?"}
                </div>
                <p className="text-[11px] text-[var(--text-muted)]">{e.evidence_excerpt}</p>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}
