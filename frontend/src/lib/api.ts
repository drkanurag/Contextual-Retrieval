import type { QueryResponse, TokenResponse, UserSummary } from "./types";

// Same-origin production API route proxied by Next.js rewrites or reverse proxy.
// Browsers never call hardcoded localhost:8000 in hosted deployments.
export const API_BASE = "/api/v1";

const TOKEN_KEY = "ctx_ret_access_token";
const USER_KEY = "ctx_ret_user";

type UnauthorizedListener = () => void;
let unauthorizedListener: UnauthorizedListener | null = null;

export function setUnauthorizedHandler(fn: UnauthorizedListener | null): void {
  unauthorizedListener = fn;
}

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

export function getStoredUser(): UserSummary | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as UserSummary;
  } catch {
    return null;
  }
}

export function setAuthSession(session: TokenResponse): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(TOKEN_KEY, session.access_token);
  window.localStorage.setItem(USER_KEY, JSON.stringify(session.user));
}

export function clearAuthSession(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(TOKEN_KEY);
  window.localStorage.removeItem(USER_KEY);
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(message: string, status: number, code = "api_error") {
    super(message);
    this.status = status;
    this.code = code;
  }
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers);
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(options.body instanceof FormData) && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    ...options,
    headers,
  });

  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    let code = "api_error";
    try {
      const errBody = await res.json();
      msg = errBody.error || errBody.detail || msg;
      code = errBody.code || code;
    } catch {
      // keep fallback
    }
    if (res.status === 401 && !path.includes("/auth/login") && !path.includes("/auth/register")) {
      clearAuthSession();
      unauthorizedListener?.();
    }
    throw new ApiError(msg, res.status, code);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export interface StreamEventCallbacks {
  onStage?: (stage: { stage: string; label: string }) => void;
  onMeta?: (meta: {
    conversation_id: string;
    intent: string;
    authorized_documents: number;
    candidate_count: number;
  }) => void;
  onFinal?: (payload: QueryResponse) => void;
  onError?: (message: string) => void;
}

export function parseSseFrames(chunkBuffer: string): { frames: Array<Record<string, unknown>>; rest: string } {
  const normalized = chunkBuffer.replace(/\r\n/g, "\n");
  const blocks = normalized.split("\n\n");
  const rest = blocks.pop() ?? "";
  const frames: Array<Record<string, unknown>> = [];
  for (const block of blocks) {
    const dataLines = block
      .split("\n")
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trim());
    if (dataLines.length === 0) continue;
    try {
      frames.push(JSON.parse(dataLines.join("\n")) as Record<string, unknown>);
    } catch {
      // Skip malformed partial frame
    }
  }
  return { frames, rest };
}

export async function streamQuery(
  body: {
    query: string;
    top_k?: number;
    conversation_id?: string | null;
    mode?: string;
    use_reranker?: boolean;
  },
  callbacks: StreamEventCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const token = getStoredToken();
  const res = await fetch(`${API_BASE}/query/stream`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(body),
    signal,
  });

  if (res.status === 401) {
    clearAuthSession();
    unauthorizedListener?.();
    throw new ApiError("Session expired. Please sign in again.", 401, "auth_required");
  }
  if (!res.ok || !res.body) {
    throw new ApiError(`Streaming query failed (${res.status})`, res.status);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let receivedTerminal = false;

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const { frames, rest } = parseSseFrames(buffer);
    buffer = rest;
    for (const evt of frames) {
      const t = evt.type;
      if (t === "stage") {
        callbacks.onStage?.({ stage: String(evt.stage), label: String(evt.label || evt.stage) });
      } else if (t === "meta") {
        callbacks.onMeta?.(evt as never);
      } else if (t === "final") {
        receivedTerminal = true;
        callbacks.onFinal?.(evt.payload as QueryResponse);
      } else if (t === "error") {
        receivedTerminal = true;
        callbacks.onError?.(String(evt.error || "Query execution failed."));
      }
    }
  }

  if (!receivedTerminal && !signal?.aborted) {
    callbacks.onError?.("Connection closed before receiving a final validated answer.");
  }
}
