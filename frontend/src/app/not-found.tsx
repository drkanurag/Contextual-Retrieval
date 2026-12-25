import React from "react";
import Link from "next/link";
import { Compass, Home } from "lucide-react";

export default function NotFoundPage() {
  return (
    <div className="min-h-[70vh] flex items-center justify-center p-6">
      <div className="card max-w-md w-full p-8 text-center space-y-4">
        <p className="font-mono text-sm font-semibold text-[var(--accent)]">404</p>
        <h1 className="text-xl font-semibold tracking-tight">Page not found</h1>
        <p className="text-sm text-[var(--text-muted)]">
          The page you requested does not exist or may have moved.
        </p>
        <div className="flex justify-center gap-2">
          <Link href="/" className="btn-primary inline-flex items-center gap-1.5 text-xs">
            <Home className="h-3.5 w-3.5" /> Home
          </Link>
          <Link href="/explorer" className="btn-secondary inline-flex items-center gap-1.5 text-xs">
            <Compass className="h-3.5 w-3.5" /> Context Explorer
          </Link>
        </div>
      </div>
    </div>
  );
}
