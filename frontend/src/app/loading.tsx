import React from "react";

export default function Loading() {
  return (
    <div className="p-6 max-w-7xl mx-auto space-y-4" role="status" aria-live="polite" aria-label="Loading page content">
      <div className="h-8 w-56 rounded-lg bg-[var(--surface-subtle)] animate-pulse" />
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="h-28 card animate-pulse" />
        <div className="h-28 card animate-pulse" />
        <div className="h-28 card animate-pulse" />
      </div>
      <div className="h-56 card animate-pulse" />
    </div>
  );
}
