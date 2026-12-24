"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { ShieldCheck, Loader2 } from "lucide-react";
import { apiFetch } from "@/lib/api";
import type { TokenResponse } from "@/lib/types";
import { useAuth } from "@/components/Providers";

export default function LoginPage() {
  const router = useRouter();
  const { login } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const endpoint = mode === "login" ? "/auth/login" : "/auth/register";
      const body =
        mode === "login" ? { email, password } : { email, full_name: fullName, password };
      const res = await apiFetch<TokenResponse>(endpoint, {
        method: "POST",
        body: JSON.stringify(body),
      });
      login(res);
      router.push("/workspace");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center p-4 bg-[var(--surface)]">
      <div className="w-full max-w-md card p-8 shadow-sm">
        <div className="flex items-center gap-3 mb-6">
          <div className="h-10 w-10 rounded-xl bg-brand-600 text-white flex items-center justify-center">
            <ShieldCheck className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight">Contextual Retrieval AI</h1>
            <p className="text-xs text-[var(--text-muted)]">
              Evidence-grounded RAG research platform
            </p>
          </div>
        </div>

        <div className="flex rounded-lg bg-[var(--surface-subtle)] p-1 mb-6" role="tablist">
          <button
            role="tab"
            aria-selected={mode === "login"}
            onClick={() => setMode("login")}
            className={`flex-1 text-xs font-medium py-1.5 rounded-md transition ${
              mode === "login"
                ? "bg-[var(--surface-elevated)] shadow-sm text-[var(--text-primary)]"
                : "text-[var(--text-muted)]"
            }`}
          >
            Sign In
          </button>
          <button
            role="tab"
            aria-selected={mode === "register"}
            onClick={() => setMode("register")}
            className={`flex-1 text-xs font-medium py-1.5 rounded-md transition ${
              mode === "register"
                ? "bg-[var(--surface-elevated)] shadow-sm text-[var(--text-primary)]"
                : "text-[var(--text-muted)]"
            }`}
          >
            Create Account
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "register" && (
            <div>
              <label htmlFor="fullName" className="block text-xs font-medium mb-1">
                Full Name
              </label>
              <input
                id="fullName"
                type="text"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                className="input-base w-full"
                placeholder="Jane Researcher"
              />
            </div>
          )}

          <div>
            <label htmlFor="email" className="block text-xs font-medium mb-1">
              {mode === "login" ? "Username / Email" : "Email Address"}
            </label>
            <input
              id="email"
              type={mode === "login" ? "text" : "email"}
              required
              autoComplete="username"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="input-base w-full"
              placeholder={mode === "login" ? "admin" : "user@example.com"}
            />
          </div>

          <div>
            <label htmlFor="password" className="block text-xs font-medium mb-1">
              Password
            </label>
            <input
              id="password"
              type="password"
              required
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="input-base w-full"
              placeholder="••••••••••"
            />
          </div>

          {error && (
            <div
              role="alert"
              className="text-xs text-rose-700 dark:text-rose-300 bg-rose-500/10 border border-rose-500/20 rounded-lg p-3"
            >
              {error}
            </div>
          )}

          <button type="submit" disabled={loading} className="btn-primary w-full flex items-center justify-center gap-2">
            {loading && <Loader2 className="h-4 w-4 animate-spin" />}
            {mode === "login" ? "Sign In" : "Create Account"}
          </button>
        </form>

        <div className="mt-6 pt-5 border-t border-[var(--border)] text-[11px] text-[var(--text-muted)] space-y-1">
          <p className="font-medium text-[var(--text-secondary)]">Local dev workspace:</p>
          <p>
            Configure demo credentials via <code>DEMO_ADMIN_EMAIL</code> /{" "}
            <code>DEMO_ADMIN_PASSWORD</code> in <code>.env</code>.
          </p>
        </div>
      </div>
    </div>
  );
}
