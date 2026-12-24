"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  BookOpen,
  Check,
  Copy,
  Loader2,
  Plus,
  RotateCcw,
  Send,
  ShieldAlert,
  Square,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import { apiFetch, streamQuery } from "@/lib/api";
import type { Citation, ConversationItem, QueryResponse } from "@/lib/types";
import { StatusBadge } from "@/components/StatusBadge";
import { useAuth } from "@/components/Providers";

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  evidence_status?: string | null;
  redacted?: boolean;
  citations?: Citation[];
  conflicting_evidence?: string[];
  limitations?: string[];
  retrieval_run_id?: string | null;
  latency_ms?: number;
  intent?: string;
  failed?: boolean;
  cancelled?: boolean;
}

export default function ChatPage() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const abortRef = useRef<AbortController | null>(null);
  const activeRequestRef = useRef<string | null>(null);

  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [mode, setMode] = useState("contextual_hybrid");
  const [useReranker, setUseReranker] = useState(true);
  const [streaming, setStreaming] = useState(false);
  const [stageLabel, setStageLabel] = useState<string | null>(null);
  const [selectedCitation, setSelectedCitation] = useState<Citation | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [feedbackSent, setFeedbackSent] = useState<Record<string, number>>({});
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
      activeRequestRef.current = null;
    };
  }, []);

  const { data: conversations = [] } = useQuery({
    queryKey: ["conversations", user?.id],
    queryFn: () => apiFetch<ConversationItem[]>("/conversations"),
    enabled: Boolean(user),
  });

  const cancelActive = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    activeRequestRef.current = null;
    setStreaming(false);
    setStageLabel(null);
  };

  const loadConversation = async (id: string) => {
    cancelActive();
    setError(null);
    const reqId = crypto.randomUUID();
    activeRequestRef.current = reqId;
    try {
      const data = await apiFetch<{ id: string; title: string; messages: ChatMessage[] }>(
        `/conversations/${id}`
      );
      if (activeRequestRef.current !== reqId) return;
      setConversationId(data.id);
      setMessages(data.messages);
      setSelectedCitation(null);
    } catch (err) {
      if (activeRequestRef.current === reqId) {
        setError(err instanceof Error ? err.message : "Failed to load conversation.");
      }
    }
  };

  const startNew = () => {
    cancelActive();
    setConversationId(null);
    setMessages([]);
    setSelectedCitation(null);
    setError(null);
  };

  const runPrompt = async (promptText: string) => {
    const trimmed = promptText.trim();
    if (!trimmed || streaming) return;
    setError(null);
    const reqId = crypto.randomUUID();
    activeRequestRef.current = reqId;

    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: "user", content: trimmed };
    const tempAsstId = `a-${Date.now()}`;
    setMessages((prev) => [...prev, userMsg, { id: tempAsstId, role: "assistant", content: "" }]);
    setInput("");
    setStreaming(true);
    setStageLabel("Understanding query");

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamQuery(
        {
          query: trimmed,
          conversation_id: conversationId,
          mode,
          use_reranker: useReranker,
          top_k: 8,
        },
        {
          onStage: (st) => {
            if (activeRequestRef.current === reqId) setStageLabel(st.label);
          },
          onMeta: (meta) => {
            if (activeRequestRef.current === reqId) setConversationId(meta.conversation_id);
          },
          onFinal: (payload: QueryResponse) => {
            if (activeRequestRef.current !== reqId) return;
            setConversationId(payload.conversation_id);
            setMessages((prev) =>
              prev.map((m) =>
                m.id === tempAsstId
                  ? {
                      id: payload.message_id,
                      role: "assistant",
                      content: payload.answer,
                      evidence_status: payload.evidence_status,
                      citations: payload.citations,
                      conflicting_evidence: payload.conflicting_evidence,
                      limitations: payload.limitations,
                      retrieval_run_id: payload.retrieval_run_id,
                      latency_ms: payload.latency_ms,
                      intent: payload.intent,
                    }
                  : m
              )
            );
            if (payload.citations.length > 0) setSelectedCitation(payload.citations[0]);
            qc.invalidateQueries({ queryKey: ["conversations", user?.id] });
          },
          onError: (msg) => {
            if (activeRequestRef.current !== reqId) return;
            setError(msg);
            setInput(trimmed);
            setMessages((prev) =>
              prev.map((m) => (m.id === tempAsstId ? { ...m, content: msg, failed: true } : m))
            );
          },
        },
        controller.signal
      );
    } catch (err) {
      if (activeRequestRef.current !== reqId) return;
      if ((err as Error).name === "AbortError") {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === tempAsstId ? { ...m, content: "Request cancelled.", cancelled: true } : m
          )
        );
      } else {
        const msg = err instanceof Error ? err.message : "Query failed.";
        setError(msg);
        setInput(trimmed);
        setMessages((prev) =>
          prev.map((m) => (m.id === tempAsstId ? { ...m, content: msg, failed: true } : m))
        );
      }
    } finally {
      if (activeRequestRef.current === reqId) {
        setStreaming(false);
        setStageLabel(null);
        abortRef.current = null;
      }
    }
  };

  const sendFeedback = async (msg: ChatMessage, rating: number) => {
    try {
      await apiFetch("/feedback", {
        method: "POST",
        body: JSON.stringify({
          message_id: msg.id,
          retrieval_run_id: msg.retrieval_run_id,
          rating,
          category: "answer_quality",
        }),
      });
      setFeedbackSent((prev) => ({ ...prev, [msg.id]: rating }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save feedback.");
    }
  };

  const renderContentWithCitations = (text: string, citations: Citation[] = []) => {
    const map = new Map(citations.map((c) => [c.source_id, c]));
    return text.split(/(\[S\d+\])/g).map((part, idx) => {
      const m = part.match(/^\[(S\d+)\]$/);
      if (m && map.has(m[1])) {
        const cit = map.get(m[1])!;
        return (
          <button
            key={idx}
            type="button"
            onClick={() => setSelectedCitation(cit)}
            className="inline-flex items-center px-1.5 py-0.2 mx-0.5 text-[11px] font-mono font-semibold rounded bg-[var(--accent)]/15 text-[var(--accent)] hover:bg-[var(--accent)]/25 transition"
          >
            {m[1]}
          </button>
        );
      }
      return <span key={idx}>{part}</span>;
    });
  };

  const lastUserMessage = [...messages].reverse().find((m) => m.role === "user");

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 h-[calc(100vh-7rem)] min-h-[540px]">
      {/* Left: Conversations & Config */}
      <aside className="hidden lg:flex lg:col-span-3 card flex-col overflow-hidden">
        <div className="p-3 border-b border-[var(--border)] flex items-center justify-between">
          <span className="text-xs font-semibold">Research Sessions</span>
          <button onClick={startNew} className="btn-secondary text-xs py-1 px-2 inline-flex items-center gap-1">
            <Plus className="h-3.5 w-3.5" /> New
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-2 space-y-1">
          {conversations.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)] p-3">No sessions yet.</p>
          ) : (
            conversations.map((c) => (
              <button
                key={c.id}
                onClick={() => loadConversation(c.id)}
                className={`w-full text-left px-3 py-2 rounded-lg text-xs truncate transition ${
                  conversationId === c.id
                    ? "bg-[var(--accent)]/15 text-[var(--accent)] font-medium"
                    : "hover:bg-[var(--surface-subtle)] text-[var(--text-secondary)]"
                }`}
              >
                {c.title}
              </button>
            ))
          )}
        </div>
        <div className="p-3 border-t border-[var(--border)] space-y-2 text-xs">
          <label className="block font-medium text-[var(--text-muted)]">Retrieval Mode</label>
          <select value={mode} onChange={(e) => setMode(e.target.value)} className="input-base w-full text-xs">
            <option value="contextual_hybrid">Contextual Hybrid (RRF)</option>
            <option value="contextual_bm25">Contextual BM25</option>
            <option value="contextual_dense">Contextual Embeddings</option>
            <option value="hybrid">Traditional Hybrid (RRF)</option>
            <option value="bm25">Standard BM25</option>
            <option value="dense">Traditional Dense</option>
          </select>
          <label className="flex items-center gap-2 cursor-pointer">
            <input type="checkbox" checked={useReranker} onChange={(e) => setUseReranker(e.target.checked)} />
            <span>Enable reranking + MMR</span>
          </label>
        </div>
      </aside>

      {/* Center: Stream & Input */}
      <section className="lg:col-span-6 card flex flex-col overflow-hidden">
        <div className="px-4 py-3 border-b border-[var(--border)] flex items-center justify-between">
          <div>
            <h1 className="text-sm font-semibold">Evidence-Grounded Research Chat</h1>
            <p className="text-[11px] text-[var(--text-muted)]">
              Real stage progress · exact-excerpt citations · revoked history auto-redacted.
            </p>
          </div>
          <button onClick={startNew} className="lg:hidden btn-secondary text-xs py-1 px-2">New</button>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {messages.length === 0 && (
            <div className="h-full flex flex-col items-center justify-center text-center max-w-md mx-auto space-y-3">
              <BookOpen className="h-8 w-8 text-[var(--accent)]/70" />
              <p className="text-sm font-medium">Ask across your authorized documents</p>
              <div className="flex flex-wrap justify-center gap-2">
                {[
                  "Compare bearing temperature limits between PUMP-104B SOP and legacy 2024 manual",
                  "What is the target RPO and RTO in DR-2026?",
                ].map((q) => (
                  <button
                    key={q}
                    onClick={() => runPrompt(q)}
                    className="text-xs px-3 py-1.5 rounded-full border border-[var(--border)] hover:border-[var(--accent)] text-[var(--text-secondary)]"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((m) => (
            <div
              key={m.id}
              className={`rounded-xl p-4 text-sm ${
                m.role === "user"
                  ? "bg-[var(--accent)] text-white ml-8"
                  : m.redacted
                  ? "bg-amber-500/10 border border-amber-500/30 mr-4 space-y-2"
                  : "bg-[var(--surface-subtle)] border border-[var(--border)] mr-4 space-y-3"
              }`}
            >
              {m.role === "assistant" && m.redacted && (
                <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-800 dark:text-amber-300">
                  <ShieldAlert className="h-4 w-4" /> Historical Answer Redacted
                </div>
              )}

              {m.role === "assistant" && m.evidence_status && !m.redacted && (
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={m.evidence_status} />
                  {m.intent && <span className="text-[11px] text-[var(--text-muted)] font-mono">{m.intent}</span>}
                  {m.latency_ms !== undefined && (
                    <span className="text-[11px] text-[var(--text-muted)] ml-auto tabular-nums">
                      {m.latency_ms.toFixed(1)} ms
                    </span>
                  )}
                </div>
              )}

              <div className="whitespace-pre-wrap leading-relaxed">
                {m.role === "assistant" && !m.content && streaming ? (
                  <span className="inline-flex items-center gap-2 text-xs text-[var(--text-muted)]" role="status" aria-live="polite">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    {stageLabel || "Processing…"}
                  </span>
                ) : m.role === "assistant" ? (
                  renderContentWithCitations(m.content, m.citations)
                ) : (
                  m.content
                )}
              </div>

              {m.role === "assistant" && m.conflicting_evidence && m.conflicting_evidence.length > 0 && (
                <div className="p-2.5 rounded-lg bg-orange-500/10 border border-orange-500/30 text-xs text-orange-800 dark:text-orange-200 space-y-1">
                  <div className="font-semibold flex items-center gap-1.5">
                    <AlertTriangle className="h-3.5 w-3.5" /> Potential Conflicting Evidence
                  </div>
                  {m.conflicting_evidence.map((c, i) => <p key={i}>{c}</p>)}
                </div>
              )}

              {m.role === "assistant" && m.citations && m.citations.length > 0 && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {m.citations.map((cit) => (
                    <button
                      key={cit.source_id}
                      onClick={() => setSelectedCitation(cit)}
                      className={`text-[11px] px-2 py-1 rounded-md border transition flex items-center gap-1 ${
                        selectedCitation?.source_id === cit.source_id
                          ? "border-[var(--accent)] bg-[var(--accent)]/10 text-[var(--accent)]"
                          : "border-[var(--border)] bg-[var(--surface-elevated)] text-[var(--text-secondary)]"
                      }`}
                    >
                      <span className="font-mono font-semibold">[{cit.source_id}]</span>
                      <span className="truncate max-w-[140px]">{cit.title}</span>
                    </button>
                  ))}
                </div>
              )}

              {m.role === "assistant" && m.content && !streaming && !m.redacted && !m.failed && !m.cancelled && (
                <div className="flex items-center gap-2 pt-1 text-[var(--text-muted)]">
                  <button
                    aria-label="Copy response"
                    onClick={() => {
                      navigator.clipboard.writeText(m.content);
                      setCopiedId(m.id);
                      setTimeout(() => setCopiedId(null), 1500);
                    }}
                    className="p-1 rounded hover:bg-[var(--surface-elevated)]"
                  >
                    {copiedId === m.id ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
                  </button>
                  {lastUserMessage && (
                    <button aria-label="Regenerate response" onClick={() => runPrompt(lastUserMessage.content)} className="p-1 rounded hover:bg-[var(--surface-elevated)]">
                      <RotateCcw className="h-3.5 w-3.5" />
                    </button>
                  )}
                  <button
                    aria-label="Helpful response"
                    onClick={() => sendFeedback(m, 1)}
                    className={`p-1 rounded hover:bg-[var(--surface-elevated)] ${feedbackSent[m.id] === 1 ? "text-emerald-600" : ""}`}
                  >
                    <ThumbsUp className="h-3.5 w-3.5" />
                  </button>
                  <button
                    aria-label="Unhelpful response"
                    onClick={() => sendFeedback(m, -1)}
                    className={`p-1 rounded hover:bg-[var(--surface-elevated)] ${feedbackSent[m.id] === -1 ? "text-rose-600" : ""}`}
                  >
                    <ThumbsDown className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>

        {error && (
          <div role="alert" className="mx-4 mb-2 p-2.5 rounded-lg text-xs bg-rose-500/10 text-rose-700 dark:text-rose-300 border border-rose-500/20">
            {error}
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            runPrompt(input);
          }}
          className="p-3 border-t border-[var(--border)] flex items-end gap-2"
        >
          <textarea
            rows={1}
            aria-label="Ask a research question"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                runPrompt(input);
              }
            }}
            placeholder="Ask a question… (Enter to send, Shift+Enter for newline)"
            className="input-base flex-1 resize-none max-h-32"
            disabled={streaming}
          />
          {streaming ? (
            <button type="button" onClick={cancelActive} className="btn-secondary inline-flex items-center gap-1.5">
              <Square className="h-3.5 w-3.5" /> Stop
            </button>
          ) : (
            <button type="submit" disabled={!input.trim()} className="btn-primary inline-flex items-center gap-1.5">
              <Send className="h-3.5 w-3.5" /> Ask
            </button>
          )}
        </form>
      </section>

      {/* Right: Evidence Panel */}
      <aside className="lg:col-span-3 card p-4 flex flex-col overflow-y-auto">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-3">
          Source Evidence Inspector
        </h2>
        {!selectedCitation ? (
          <p className="text-xs text-[var(--text-muted)]">
            Click any inline <code>[S#]</code> citation to inspect its verbatim original excerpt, version, and location.
          </p>
        ) : (
          <div className="space-y-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-mono font-semibold text-sm text-[var(--accent)]">[{selectedCitation.source_id}]</span>
              <span className="px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 text-[10px] font-medium">
                {selectedCitation.verified ? "Exact Excerpt Verified" : "Unverified"}
              </span>
            </div>
            <div>
              <p className="font-semibold text-sm">{selectedCitation.title}</p>
              <p className="text-[var(--text-muted)] mt-0.5">
                v{selectedCitation.document_version} · Page {selectedCitation.page_number} · {selectedCitation.section}
              </p>
            </div>
            <div className="p-3 rounded-lg bg-[var(--surface-subtle)] border border-[var(--border)] leading-relaxed whitespace-pre-wrap">
              {selectedCitation.original_excerpt}
            </div>
            <p className="font-mono text-[10px] text-[var(--text-muted)] break-all">{selectedCitation.source_location}</p>
            <Link href={`/documents/${selectedCitation.document_id}`} className="btn-secondary w-full text-center block text-xs">
              Open Full Document
            </Link>
          </div>
        )}
      </aside>
    </div>
  );
}
