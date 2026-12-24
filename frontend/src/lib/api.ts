import type { QueryResponse, TokenResponse, UserSummary } from "./types";

// Same-origin production API route proxied by Next.js rewrites or reverse proxy.
// Authentication uses HttpOnly cookies + CSRF double-submit header — NO JWT in localStorage.
export const API_BASE = "/api/v1";

type UnauthorizedListener = () => void;
let unauthorizedListener: UnauthorizedListener | null = null;

export function setUnauthorizedHandler(fn: UnauthorizedListener | null): void {
  unauthorizedListener = fn;
}

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

// Backwards-compatible no-op stubs ensuring JWTs are never persisted to localStorage
export function getStoredToken(): string | null {
  return null;
}
export function getStoredUser(): UserSummary | null {
  return null;
}
export function setAuthSession(_session: TokenResponse): void {
  // Server sets HttpOnly `access_token` cookie and readable `csrf_token` cookie.
}
export function clearAuthSession(): void {
  // Server clears cookies on `/api/v1/auth/logout`.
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

function buildHeaders(options: RequestInit): Headers {
  const headers = new Headers(options.headers);
  const method = (options.method || "GET").toUpperCase();
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    const csrf = readCookie("csrf_token");
    if (csrf && !headers.has("X-CSRF-Token")) {
      headers.set("X-CSRF-Token", csrf);
    }
  }
  if (!(options.body instanceof FormData) && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  return headers;
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    ...options,
    headers: buildHeaders(options),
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
    if (res.status === 401 && !path.includes("/auth/login") && !path.includes("/auth/register") && !path.includes("/auth/me")) {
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
  const csrf = readCookie("csrf_token");
  const res = await fetch(`${API_BASE}/query/stream`, {
    method: "POST",
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(csrf ? { "X-CSRF-Token": csrf } : {}),
    },
    body: JSON.stringify(body),
    signal,
  });

  if (res.status === 401) {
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
