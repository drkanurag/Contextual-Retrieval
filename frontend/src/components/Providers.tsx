"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { TokenResponse, UserSummary } from "@/lib/types";
import { apiFetch, setUnauthorizedHandler } from "@/lib/api";

interface AuthContextValue {
  user: UserSummary | null;
  ready: boolean;
  login: (session: TokenResponse) => void;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue>({
  user: null,
  ready: false,
  login: () => {},
  logout: async () => {},
});

export const useAuth = () => useContext(AuthContext);

interface ThemeContextValue {
  theme: "light" | "dark";
  toggleTheme: () => void;
}

const ThemeContext = createContext<ThemeContextValue>({
  theme: "light",
  toggleTheme: () => {},
});

export const useTheme = () => useContext(ThemeContext);

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { staleTime: 15_000, retry: 1, refetchOnWindowFocus: false },
        },
      })
  );
  const [user, setUser] = useState<UserSummary | null>(null);
  const [ready, setReady] = useState(false);
  const [theme, setTheme] = useState<"light" | "dark">("light");

  const clearSessionState = useCallback(() => {
    setUser(null);
    queryClient.cancelQueries();
    queryClient.clear();
  }, [queryClient]);

  useEffect(() => {
    setUnauthorizedHandler(clearSessionState);
    return () => setUnauthorizedHandler(null);
  }, [clearSessionState]);

  useEffect(() => {
    const savedTheme = window.localStorage.getItem("ctx_theme");
    const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const active = savedTheme === "dark" || (!savedTheme && prefersDark) ? "dark" : "light";
    setTheme(active);
    document.documentElement.classList.toggle("dark", active === "dark");

    // Always validate server-side HttpOnly cookie session on mount
    apiFetch<UserSummary>("/auth/me")
      .then((serverUser) => setUser(serverUser))
      .catch(() => clearSessionState())
      .finally(() => setReady(true));
  }, [clearSessionState]);

  const login = useCallback(
    (session: TokenResponse) => {
      queryClient.clear();
      setUser(session.user);
    },
    [queryClient]
  );

  const logout = useCallback(async () => {
    const res = await apiFetch<{ logged_out: boolean }>("/auth/logout", { method: "POST" });
    if (!res?.logged_out) {
      throw new Error("Server-side session revocation could not be confirmed. Please retry.");
    }
    clearSessionState();
  }, [clearSessionState]);

  const toggleTheme = () => {
    setTheme((prev) => {
      const next = prev === "dark" ? "light" : "dark";
      document.documentElement.classList.toggle("dark", next === "dark");
      window.localStorage.setItem("ctx_theme", next);
      return next;
    });
  };

  return (
    <QueryClientProvider client={queryClient}>
      <ThemeContext.Provider value={{ theme, toggleTheme }}>
        <AuthContext.Provider value={{ user, ready, login, logout }}>
          {children}
        </AuthContext.Provider>
      </ThemeContext.Provider>
    </QueryClientProvider>
  );
}
