"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  BarChart3,
  Compass,
  FileText,
  GitBranch,
  Layers,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  MessageSquareHeart,
  Moon,
  Search,
  Settings,
  ShieldCheck,
  Sun,
  X,
} from "lucide-react";
import { useAuth, useTheme } from "./Providers";

const PUBLIC_PATHS = new Set(["/", "/login", "/explorer"]);

const NAV_ITEMS = [
  { href: "/workspace", label: "Workspace", icon: LayoutDashboard },
  { href: "/explorer", label: "Context Explorer", icon: Compass },
  { href: "/chat", label: "Research Chat", icon: MessageSquare },
  { href: "/search", label: "Hybrid Search", icon: Search },
  { href: "/documents", label: "Documents", icon: FileText },
  { href: "/pipeline", label: "Ingestion Pipeline", icon: Layers },
  { href: "/knowledge-graph", label: "Knowledge Graph", icon: GitBranch },
  { href: "/evaluations", label: "Evaluations", icon: BarChart3 },
  { href: "/feedback", label: "Feedback", icon: MessageSquareHeart },
  { href: "/monitoring", label: "Monitoring", icon: Activity },
  { href: "/admin", label: "Admin & SQL", icon: Settings, adminOnly: true },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, ready, logout } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);

  const isPublic = PUBLIC_PATHS.has(pathname);

  useEffect(() => {
    if (ready && !user && !isPublic) {
      router.replace("/login");
    }
  }, [ready, user, isPublic, router]);

  // Public marketing landing, login, and isolated explorer render without forcing auth sidebar
  if (pathname === "/" || pathname === "/login") {
    return <>{children}</>;
  }

  if (pathname === "/explorer" && !user) {
    return (
      <div className="min-h-screen bg-[var(--surface)] text-[var(--text-primary)]">
        <header className="sticky top-0 z-30 border-b border-[var(--border)] bg-[var(--surface-elevated)]/95 backdrop-blur">
          <div className="max-w-7xl mx-auto h-16 px-4 md:px-6 flex items-center justify-between gap-4">
            <Link href="/" className="flex items-center gap-2.5 font-semibold text-sm">
              <span className="h-8 w-8 rounded-lg bg-[var(--accent)] text-white flex items-center justify-center">
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
              </span>
              <span>ContextualRAG</span>
            </Link>
            <div className="flex items-center gap-2">
              <button onClick={toggleTheme} aria-label="Toggle color theme" className="btn-secondary py-1.5 px-2.5">
                {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
              </button>
              <Link href="/login" className="btn-primary text-xs py-2">
                Sign In
              </Link>
            </div>
          </div>
        </header>
        <main id="main-content" className="max-w-7xl mx-auto p-4 md:p-8">
          {children}
        </main>
      </div>
    );
  }

  if (!ready || !user) {
    return (
      <div className="min-h-screen flex items-center justify-center text-sm text-[var(--text-muted)]">
        Validating session…
      </div>
    );
  }

  const visibleNav = NAV_ITEMS.filter((n) => !n.adminOnly || user.role === "admin");

  return (
    <div className="min-h-screen flex bg-[var(--surface)] text-[var(--text-primary)]">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 btn-primary text-xs"
      >
        Skip to main content
      </a>

      {mobileOpen && (
        <button
          aria-label="Close navigation menu"
          className="fixed inset-0 bg-black/40 z-30 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      <aside
        aria-label="Workspace Navigation"
        className={`fixed lg:sticky top-0 left-0 z-40 h-screen w-64 shrink-0 border-r border-[var(--border)] bg-[var(--surface-elevated)] flex flex-col transition-transform lg:translate-x-0 ${
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="h-16 px-5 flex items-center justify-between border-b border-[var(--border)]">
          <Link href="/" className="flex items-center gap-2.5 font-semibold text-sm tracking-tight">
            <span className="h-8 w-8 rounded-lg bg-[var(--accent)] text-white flex items-center justify-center">
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            </span>
            <span>ContextualRAG</span>
          </Link>
          <button
            aria-label="Close menu"
            className="lg:hidden p-1.5 rounded-md hover:bg-[var(--surface-subtle)]"
            onClick={() => setMobileOpen(false)}
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 overflow-y-auto p-3 space-y-1">
          {visibleNav.map((item) => {
            const active = pathname === item.href || (item.href !== "/workspace" && pathname.startsWith(item.href));
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileOpen(false)}
                className={`flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
                  active
                    ? "bg-[var(--accent)] text-white shadow-sm"
                    : "text-[var(--text-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--text-primary)]"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="p-3 border-t border-[var(--border)] space-y-2">
          <div className="px-2.5 py-2 rounded-lg bg-[var(--surface-subtle)]">
            <p className="text-xs font-semibold truncate">{user.full_name}</p>
            <p className="text-[11px] text-[var(--text-muted)] truncate">
              {user.email} · {user.role}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={toggleTheme}
              aria-label="Toggle color theme"
              className="btn-secondary flex-1 flex items-center justify-center gap-1.5 text-xs py-1.5"
            >
              {theme === "dark" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
              {theme === "dark" ? "Light" : "Dark"}
            </button>
            <button
              onClick={async () => {
                setLogoutError(null);
                try {
                  await logout();
                  router.push("/login");
                } catch (err) {
                  setLogoutError(
                    err instanceof Error ? err.message : "Sign out failed; please retry."
                  );
                }
              }}
              aria-label="Sign out"
              className="btn-secondary flex items-center justify-center gap-1.5 text-xs py-1.5 px-3"
            >
              <LogOut className="h-3.5 w-3.5" />
            </button>
          </div>
          {logoutError && (
            <p role="alert" className="text-[11px] text-rose-600 dark:text-rose-400 px-1">
              {logoutError}
            </p>
          )}
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className="lg:hidden h-14 px-4 flex items-center gap-3 border-b border-[var(--border)] bg-[var(--surface-elevated)] sticky top-0 z-20">
          <button
            aria-label="Open navigation menu"
            className="p-1.5 rounded-md hover:bg-[var(--surface-subtle)]"
            onClick={() => setMobileOpen(true)}
          >
            <Menu className="h-5 w-5" />
          </button>
          <span className="font-semibold text-sm">ContextualRAG</span>
        </header>
        <main id="main-content" className="flex-1 p-4 md:p-6 lg:p-8 max-w-7xl w-full mx-auto reveal-up">
          {children}
        </main>
      </div>
    </div>
  );
}
