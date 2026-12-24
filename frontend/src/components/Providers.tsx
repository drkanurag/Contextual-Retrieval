"use client";

import React, { createContext, useContext, useEffect, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { TokenResponse, UserSummary } from "@/lib/types";
import { clearAuthSession, getStoredToken, getStoredUser, setAuthSession } from "@/lib/api";

interface AuthContextValue {
  user: UserSummary | null;
  ready: boolean;
  login: (session: TokenResponse) => void;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue>({
  user: null,
  ready: false,
  login: () => {},
  logout: () => {},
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

  useEffect(() => {
    const token = getStoredToken();
    const storedUser = getStoredUser();
    if (token && storedUser) setUser(storedUser);
    const savedTheme = window.localStorage.getItem("ctx_theme");
    const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const active = savedTheme === "dark" || (!savedTheme && prefersDark) ? "dark" : "light";
    setTheme(active);
    document.documentElement.classList.toggle("dark", active === "dark");
    setReady(true);
  }, []);

  const login = (session: TokenResponse) => {
    setAuthSession(session);
    setUser(session.user);
  };

  const logout = () => {
    clearAuthSession();
    setUser(null);
    queryClient.clear();
  };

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
