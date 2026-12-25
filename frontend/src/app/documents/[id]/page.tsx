"use client";

import React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, AlertTriangle } from "lucide-react";
import { apiFetch, formatBytes } from "@/lib/api";
import type { ChunkSummary, DocumentSummary, DocumentVersionSummary } from "@/lib/types";
import { StatusBadge } from "@/components/StatusBadge";

export default function DocumentPreviewPage() {
  const params = useParams<{ id: string }>();
  const docId = params.id;

  const { data: doc, isLoading } = useQuery({
    queryKey: ["document", docId],
    queryFn: () => apiFetch<DocumentSummary>(`/documents/${docId}`),
  });
  const { data: chunks = [] } = useQuery({
    queryKey: ["document-chunks", docId],
    queryFn: () => apiFetch<ChunkSummary[]>(`/documents/${docId}/chunks`),
    enabled: Boolean(docId),
  });
  const { data: versions = [] } = useQuery({
    queryKey: ["document-versions", docId],
    queryFn: () => apiFetch<DocumentVersionSummary[]>(`/documents/${docId}/versions`),
    enabled: Boolean(docId),
  });

  if (isLoading) return <div className="p-8 text-sm text-[var(--text-muted)]">Loading document preview…</div>;
  if (!doc) return <div className="card p-6 text-sm text-rose-600">Document not found or access denied.</div>;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-1">
          <Link href="/documents" className="text-xs text-[var(--text-muted)] hover:text-brand-600 inline-flex items-center gap-1">
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Documents
          </Link>
          <h1 className="text-2xl font-semibold tracking-tight">{doc.title}</h1>
          <p className="text-xs text-[var(--text-muted)] font-mono">
            {doc.filename} · {formatBytes(doc.file_size_bytes)} · {doc.chunk_count} chunks · {doc.page_count} page(s) · sha256:{doc.content_hash.slice(0, 12)}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <StatusBadge status={doc.status} />
          <span className="text-xs px-2 py-0.5 rounded-full border border-[var(--border)] capitalize">
            {doc.visibility}
          </span>
        </div>
      </div>

      {/* Version History */}
      <section className="card p-5 space-y-3">
        <h2 className="text-sm font-semibold">Version History & Provenance</h2>
        <div
          className="overflow-x-auto focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2"
          tabIndex={0}
          role="region"
          aria-label="Document version history table"
        >
          <table className="w-full text-xs text-left">
            <caption className="sr-only">Document version history and provenance</caption>
            <thead className="text-[var(--text-muted)] border-b border-[var(--border)]">
              <tr>
                <th className="py-2 pr-4">Version</th>
                <th className="py-2 pr-4">Status</th>
                <th className="py-2 pr-4">Active</th>
                <th className="py-2 pr-4">Strategy</th>
                <th className="py-2 pr-4">Embedding Model</th>
                <th className="py-2">Context Model / Prompt</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {versions.map((v) => (
                <tr key={v.id}>
                  <td className="py-2 pr-4 font-mono">v{v.version_number}</td>
                  <td className="py-2 pr-4"><StatusBadge status={v.status} /></td>
                  <td className="py-2 pr-4">{v.is_active ? "Yes" : "No"}</td>
                  <td className="py-2 pr-4 font-mono">{v.chunking_strategy} ({v.chunk_size}/{v.chunk_overlap})</td>
                  <td className="py-2 pr-4 font-mono">{v.embedding_model_version || "—"}</td>
                  <td className="py-2 font-mono">{v.contextualization_model_version || "—"} / {v.prompt_version || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Chunk Inspector */}
      <section className="space-y-3">
        <h2 className="text-sm font-semibold">
          Chunk Inspector (Original Source vs Generated Context Aid)
        </h2>
        {chunks.map((c) => (
          <article key={c.chunk_id} className="card p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="font-medium">
                Chunk #{c.chunk_position} · {c.section_heading} (p.{c.page_number})
              </div>
              <div className="flex items-center gap-2 font-mono text-[11px] text-[var(--text-muted)]">
                {c.contains_prompt_injection_signal && (
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-orange-500/15 text-orange-700 dark:text-orange-300">
                    <AlertTriangle className="h-3 w-3" /> Injection Signal Flagged
                  </span>
                )}
                <span>{c.token_count} tok</span>
                <span>id:{c.chunk_id.slice(0, 10)}</span>
              </div>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
              <div className="p-3 rounded-lg bg-[var(--surface-subtle)] border border-[var(--border)]">
                <p className="font-semibold text-[var(--text-secondary)] mb-1">
                  Original Text (cited as evidence)
                </p>
                <p className="whitespace-pre-wrap leading-relaxed">{c.original_text}</p>
              </div>
              <div className="p-3 rounded-lg bg-brand-600/5 border border-brand-500/20">
                <p className="font-semibold text-brand-700 dark:text-brand-100 mb-1">
                  Generated Context (indexing aid only)
                </p>
                <p className="whitespace-pre-wrap leading-relaxed text-[var(--text-secondary)]">
                  {c.generated_context}
                </p>
              </div>
            </div>
          </article>
        ))}
      </section>
    </div>
  );
}
