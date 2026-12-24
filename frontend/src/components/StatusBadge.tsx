import React from "react";

const STATUS_STYLES: Record<string, string> = {
  READY: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30",
  SUPPORTED: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30",
  PARTIALLY_SUPPORTED: "bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30",
  CONFLICTING_EVIDENCE: "bg-orange-500/15 text-orange-700 dark:text-orange-300 border-orange-500/30",
  INSUFFICIENT_EVIDENCE: "bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30",
  FAILED: "bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30",
  CANCELLED: "bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30",
  UPLOADED: "bg-indigo-500/15 text-indigo-700 dark:text-indigo-300 border-indigo-500/30",
  VALIDATING: "bg-indigo-500/15 text-indigo-700 dark:text-indigo-300 border-indigo-500/30",
  PARSING: "bg-indigo-500/15 text-indigo-700 dark:text-indigo-300 border-indigo-500/30",
  CHUNKING: "bg-indigo-500/15 text-indigo-700 dark:text-indigo-300 border-indigo-500/30",
  CONTEXTUALIZING: "bg-indigo-500/15 text-indigo-700 dark:text-indigo-300 border-indigo-500/30",
  EMBEDDING: "bg-indigo-500/15 text-indigo-700 dark:text-indigo-300 border-indigo-500/30",
  INDEXING: "bg-indigo-500/15 text-indigo-700 dark:text-indigo-300 border-indigo-500/30",
};

export function StatusBadge({ status }: { status: string }) {
  const cls =
    STATUS_STYLES[status] ||
    "bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30";
  const label = status.replace(/_/g, " ");
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 text-[11px] font-medium rounded-full border ${cls}`}
    >
      {label}
    </span>
  );
}
