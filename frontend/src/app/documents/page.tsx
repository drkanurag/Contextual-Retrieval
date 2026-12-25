"use client";

import React, { useRef, useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, RefreshCw, Shield, Trash2, UploadCloud, Loader2 } from "lucide-react";
import { apiFetch, formatBytes } from "@/lib/api";
import type { DocumentSummary } from "@/lib/types";
import { StatusBadge } from "@/components/StatusBadge";

export default function DocumentsPage() {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [search, setSearch] = useState("");
  const [uploading, setUploading] = useState(false);
  const [visibility, setVisibility] = useState("tenant");
  const [strategy, setStrategy] = useState("structure_aware");
  const [dragOver, setDragOver] = useState(false);
  const [msg, setMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [permDoc, setPermDoc] = useState<DocumentSummary | null>(null);
  const [permVis, setPermVis] = useState("tenant");
  const [deleteDoc, setDeleteDoc] = useState<DocumentSummary | null>(null);

  const { data, isLoading, refetch } = useQuery({
    queryKey: ["documents", search],
    queryFn: () =>
      apiFetch<{ items: DocumentSummary[]; total: number }>(
        `/documents${search ? `?search=${encodeURIComponent(search)}` : ""}`
      ),
  });

  const handleUpload = async (file: File) => {
    setUploading(true);
    setMsg(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("visibility", visibility);
      fd.append("chunking_strategy", strategy);
      fd.append("sync", "true");
      const res = await apiFetch<{ document: DocumentSummary }>("/documents/upload", {
        method: "POST",
        body: fd,
      });
      setMsg({ type: "ok", text: `Uploaded & indexed '${res.document.title}' (${res.document.status}).` });
      qc.invalidateQueries({ queryKey: ["documents"] });
      qc.invalidateQueries({ queryKey: ["dashboard-summary"] });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Upload failed." });
    } finally {
      setUploading(false);
    }
  };

  const handleReindex = async (id: string) => {
    setMsg(null);
    try {
      await apiFetch(`/documents/${id}/reindex?sync=true`, { method: "POST" });
      setMsg({ type: "ok", text: "Document reindexed atomically as a new version." });
      refetch();
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Reindex failed." });
    }
  };

  const handleSavePermissions = async () => {
    if (!permDoc) return;
    try {
      await apiFetch(`/documents/${permDoc.id}/permissions`, {
        method: "PUT",
        body: JSON.stringify({ visibility: permVis, grants: [] }),
      });
      setMsg({ type: "ok", text: `Updated permissions for '${permDoc.title}' to ${permVis}.` });
      setPermDoc(null);
      refetch();
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Permission update failed." });
    }
  };

  const handleDelete = async () => {
    if (!deleteDoc) return;
    try {
      await apiFetch(`/documents/${deleteDoc.id}`, { method: "DELETE" });
      setMsg({ type: "ok", text: `Deleted '${deleteDoc.title}' and purged indexes/caches.` });
      setDeleteDoc(null);
      refetch();
      qc.invalidateQueries({ queryKey: ["dashboard-summary"] });
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Delete failed." });
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Document Management</h1>
        <p className="text-sm text-[var(--text-muted)]">
          Upload multi-format files, choose chunking strategies, manage permissions, reindex versions, or delete safely.
        </p>
      </div>

      {/* Upload Dropzone */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          const f = e.dataTransfer.files?.[0];
          if (f) handleUpload(f);
        }}
        className={`card p-6 border-2 border-dashed transition-colors ${
          dragOver ? "border-brand-600 bg-brand-600/5" : "border-[var(--border)]"
        }`}
      >
        <div className="flex flex-col md:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="h-11 w-11 rounded-xl bg-brand-600/10 text-brand-600 flex items-center justify-center">
              {uploading ? <Loader2 className="h-5 w-5 animate-spin" /> : <UploadCloud className="h-5 w-5" />}
            </div>
            <div>
              <p className="text-sm font-semibold">Drag and drop a document or browse</p>
              <p className="text-xs text-[var(--text-muted)]">
                Supports PDF, DOCX, PPTX, XLSX, CSV, JSON, XML, HTML, Markdown, TXT (max 25 MB).
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select value={visibility} onChange={(e) => setVisibility(e.target.value)} className="input-base text-xs">
              <option value="tenant">Visibility: Tenant</option>
              <option value="restricted">Visibility: Restricted</option>
              <option value="private">Visibility: Private</option>
            </select>
            <select value={strategy} onChange={(e) => setStrategy(e.target.value)} className="input-base text-xs">
              <option value="structure_aware">Structure-Aware</option>
              <option value="recursive_character">Recursive Char</option>
              <option value="semantic">Semantic</option>
              <option value="sentence_based">Sentence</option>
              <option value="paragraph_based">Paragraph</option>
              <option value="parent_child">Parent-Child</option>
              <option value="sliding_window">Sliding Window</option>
              <option value="fixed_length">Fixed Length</option>
            </select>
            <input
              ref={fileRef}
              type="file"
              className="hidden"
              accept=".txt,.md,.markdown,.html,.htm,.json,.xml,.csv,.xlsx,.pdf,.docx,.pptx"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) handleUpload(f);
                e.target.value = "";
              }}
            />
            <button onClick={() => fileRef.current?.click()} disabled={uploading} className="btn-primary text-xs">
              Choose File
            </button>
          </div>
        </div>
      </div>

      {msg && (
        <div
          role={msg.type === "err" ? "alert" : "status"}
          className={`p-3 rounded-lg text-xs border ${
            msg.type === "err"
              ? "bg-rose-500/10 text-rose-700 dark:text-rose-300 border-rose-500/25"
              : "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/25"
          }`}
        >
          {msg.text}
        </div>
      )}

      {/* Search bar */}
      <div className="flex items-center justify-between gap-3">
        <input
          type="search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter authorized documents by title or filename…"
          className="input-base max-w-md w-full"
        />
        <span className="text-xs text-[var(--text-muted)]">{data?.total ?? 0} documents</span>
      </div>

      {/* Table */}
      <div
        className="card overflow-x-auto focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2"
        tabIndex={0}
        role="region"
        aria-label="Authorized documents table"
      >
        {isLoading ? (
          <div className="p-8 text-center text-sm text-[var(--text-muted)]">Loading documents…</div>
        ) : !data?.items.length ? (
          <div className="p-8 text-center text-sm text-[var(--text-muted)]">No authorized documents found.</div>
        ) : (
          <table className="w-full text-sm text-left">
            <caption className="sr-only">Authorized documents and ingestion status</caption>
            <thead className="bg-[var(--surface-subtle)] text-xs text-[var(--text-muted)] uppercase">
              <tr>
                <th className="px-4 py-3">Document</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Visibility</th>
                <th className="px-4 py-3">Version</th>
                <th className="px-4 py-3">Chunks</th>
                <th className="px-4 py-3">Size</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {data.items.map((doc) => (
                <tr key={doc.id} className="hover:bg-[var(--surface-subtle)]/50">
                  <td className="px-4 py-3">
                    <Link href={`/documents/${doc.id}`} className="font-medium hover:text-brand-600 flex items-center gap-2">
                      <FileText className="h-4 w-4 shrink-0 text-[var(--text-muted)]" />
                      <span>
                        {doc.title}
                        <span className="block text-[11px] font-mono text-[var(--text-muted)]">
                          {doc.filename}
                        </span>
                      </span>
                    </Link>
                  </td>
                  <td className="px-4 py-3"><StatusBadge status={doc.status} /></td>
                  <td className="px-4 py-3 text-xs capitalize">{doc.visibility}</td>
                  <td className="px-4 py-3 text-xs font-mono">v{doc.active_version || doc.latest_version}</td>
                  <td className="px-4 py-3 text-xs tabular-nums">{doc.chunk_count}</td>
                  <td className="px-4 py-3 text-xs tabular-nums">{formatBytes(doc.file_size_bytes)}</td>
                  <td className="px-4 py-3 text-right space-x-1 whitespace-nowrap">
                    <button
                      aria-label={`Reindex ${doc.title}`}
                      onClick={() => handleReindex(doc.id)}
                      className="p-1.5 rounded hover:bg-[var(--surface-subtle)] text-[var(--text-secondary)]"
                      title="Reindex new version"
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                    </button>
                    <button
                      aria-label={`Permissions for ${doc.title}`}
                      onClick={() => {
                        setPermDoc(doc);
                        setPermVis(doc.visibility);
                      }}
                      className="p-1.5 rounded hover:bg-[var(--surface-subtle)] text-[var(--text-secondary)]"
                      title="Manage permissions"
                    >
                      <Shield className="h-3.5 w-3.5" />
                    </button>
                    <button
                      aria-label={`Delete ${doc.title}`}
                      onClick={() => setDeleteDoc(doc)}
                      className="p-1.5 rounded hover:bg-rose-500/10 text-rose-600"
                      title="Delete document"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* Permissions Modal */}
      {permDoc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true">
          <div className="card p-6 max-w-sm w-full space-y-4">
            <h2 className="text-sm font-semibold">Manage Permissions — {permDoc.title}</h2>
            <select value={permVis} onChange={(e) => setPermVis(e.target.value)} className="input-base w-full">
              <option value="tenant">Tenant (all workspace users)</option>
              <option value="restricted">Restricted (explicit grants / admins)</option>
              <option value="private">Private (owner & admins only)</option>
            </select>
            <div className="flex justify-end gap-2">
              <button onClick={() => setPermDoc(null)} className="btn-secondary text-xs">Cancel</button>
              <button onClick={handleSavePermissions} className="btn-primary text-xs">Save Policy</button>
            </div>
          </div>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {deleteDoc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true">
          <div className="card p-6 max-w-sm w-full space-y-4">
            <h2 className="text-sm font-semibold text-rose-600">Confirm Deletion</h2>
            <p className="text-xs text-[var(--text-secondary)]">
              Deleting <strong>{deleteDoc.title}</strong> removes all versions, chunks, embeddings, BM25 entries, KG edges, object storage files, and invalidates tenant caches.
            </p>
            <div className="flex justify-end gap-2">
              <button onClick={() => setDeleteDoc(null)} className="btn-secondary text-xs">Cancel</button>
              <button onClick={handleDelete} className="px-3 py-1.5 rounded-lg bg-rose-600 text-white text-xs font-medium hover:bg-rose-700">
                Delete Permanently
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
