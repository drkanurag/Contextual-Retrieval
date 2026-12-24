"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  BarChart3,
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

const NAV_ITEMS = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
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

  useEffect(() => {
    if (ready && !user && pathname !== "/login") {
      router.replace("/login");
    }
  }, [ready, user, pathname, router]);

  if (pathname === "/login") {
    return <>{children}</>;
  }

  if (!ready || !user) {
    return (
      <div className="min-h-screen flex items-center justify-center text-sm text-[var(--text-muted)]">
        Loading workspace…
      </div>
    );
  }

  const visibleNav = NAV_ITEMS.filter((n) => !n.adminOnly || user.role === "admin");

  return (
    <div className="min-h-screen flex bg-[var(--surface)] text-[var(--text-primary)]">
      {/* Mobile overlay */}
      {mobileOpen && (
        <button
          aria-label="Close navigation menu"
          className="fixed inset-0 bg-black/40 z-30 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        aria-label="Main Navigation"
        className={`fixed lg:sticky top-0 left-0 z-40 h-screen w-64 shrink-0 border-r border-[var(--border)] bg-[var(--surface-elevated)] flex flex-col transition-transform lg:translate-x-0 ${
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="h-16 px-5 flex items-center justify-between border-b border-[var(--border)]">
          <Link href="/" className="flex items-center gap-2.5 font-semibold text-sm tracking-tight">
            <span className="h-8 w-8 rounded-lg bg-brand-600 text-white flex items-center justify-center">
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
            const active =
              item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileOpen(false)}
                className={`flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
                  active
                    ? "bg-brand-600 text-white shadow-sm"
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
              onClick={() => {
                logout();
                router.push("/login");
              }}
              aria-label="Sign out"
              className="btn-secondary flex items-center justify-center gap-1.5 text-xs py-1.5 px-3"
            >
              <LogOut className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="lg:hidden h-14 px-4 flex items-center gap-3 border-b border-[var(--border)] bg-[var(--surface-elevated)] sticky top-0 z-20">
          <button
            aria-label="Open navigation menu"
            className="p-1.5 rounded-md hover:bg-[var(--surface-subtle)]"
            onClick={() => setMobileOpen(true)}
          >
            <Menu className="h-5 w-5" />
          </button>
          <span className="font-semibold text-sm">ContextualRAG Platform</span>
        </header>
        <main className="flex-1 p-4 md:p-6 lg:p-8 max-w-7xl w-full mx-auto">
          {children}
        </main>
      </div>
    </div>
  );
}
