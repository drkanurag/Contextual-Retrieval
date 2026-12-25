"use client";

import React, { useEffect } from "react";
import Link from "next/link";
import { AlertTriangle, RotateCcw } from "lucide-react";

export default function ErrorBoundary({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("Unhandled route error:", error);
  }, [error]);

  return (
    <div className="min-h-[60vh] flex items-center justify-center p-6">
      <div className="card max-w-md w-full p-8 text-center space-y-4" role="alert">
        <div className="mx-auto h-11 w-11 rounded-full bg-rose-500/10 text-rose-600 flex items-center justify-center">
          <AlertTriangle className="h-5 w-5" aria-hidden="true" />
        </div>
        <h1 className="text-lg font-semibold">Something went wrong</h1>
        <p className="text-sm text-[var(--text-muted)]">
          An unexpected error interrupted this view. No private data has been exposed.
          {error.digest && (
            <span className="block mt-1 font-mono text-xs">Ref: {error.digest}</span>
          )}
        </p>
        <div className="flex justify-center gap-2">
          <button onClick={reset} className="btn-primary inline-flex items-center gap-1.5 text-xs">
            <RotateCcw className="h-3.5 w-3.5" /> Try again
          </button>
          <Link href="/" className="btn-secondary text-xs">
            Return home
          </Link>
        </div>
      </div>
    </div>
  );
}
