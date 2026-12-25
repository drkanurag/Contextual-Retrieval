"use client";

import React, { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { apiFetch } from "@/lib/api";

interface FeedbackRow {
  id: string;
  message_id: string | null;
  retrieval_run_id: string | null;
  rating: number;
  category: string;
  comment: string;
  created_at: string;
}

export default function FeedbackPage() {
  const qc = useQueryClient();
  const [comment, setComment] = useState("");
  const [category, setCategory] = useState("retrieval_relevance");
  const [rating, setRating] = useState(1);

  const { data: rows = [], isLoading } = useQuery({
    queryKey: ["feedback"],
    queryFn: () => apiFetch<FeedbackRow[]>("/feedback"),
  });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    await apiFetch("/feedback", {
      method: "POST",
      body: JSON.stringify({ rating, category, comment }),
    });
    setComment("");
    qc.invalidateQueries({ queryKey: ["feedback"] });
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">User Feedback Queue</h1>
        <p className="text-sm text-[var(--text-muted)]">
          Capture human relevance and citation-quality reviews to curate future evaluation datasets.
        </p>
      </div>

      <form onSubmit={submit} className="card p-5 space-y-3">
        <h2 className="text-sm font-semibold">Submit Platform Feedback</h2>
        <div className="flex flex-wrap gap-3 text-xs">
          <select value={category} onChange={(e) => setCategory(e.target.value)} className="input-base text-xs">
            <option value="retrieval_relevance">Retrieval Relevance</option>
            <option value="citation_accuracy">Citation Accuracy</option>
            <option value="answer_quality">Answer Quality</option>
            <option value="missing_evidence">Missing Evidence</option>
          </select>
          <select value={rating} onChange={(e) => setRating(Number(e.target.value))} className="input-base text-xs">
            <option value={1}>Positive (+1)</option>
            <option value={-1}>Negative (-1)</option>
          </select>
        </div>
        <textarea
          rows={2}
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          placeholder="Optional note on retrieved evidence or answer grounding…"
          className="input-base w-full"
        />
        <button type="submit" className="btn-primary text-xs">Submit Feedback</button>
      </form>

      <div
        className="card overflow-x-auto focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2"
        tabIndex={0}
        role="region"
        aria-label="Submitted feedback table"
      >
        {isLoading ? (
          <div className="p-8 text-center text-sm text-[var(--text-muted)]">Loading feedback…</div>
        ) : rows.length === 0 ? (
          <div className="p-8 text-center text-sm text-[var(--text-muted)]">No feedback submitted yet.</div>
        ) : (
          <table className="w-full text-xs text-left">
            <caption className="sr-only">Submitted feedback entries</caption>
            <thead className="bg-[var(--surface-subtle)] text-[var(--text-muted)] uppercase">
              <tr>
                <th className="px-4 py-3">Rating</th>
                <th className="px-4 py-3">Category</th>
                <th className="px-4 py-3">Comment</th>
                <th className="px-4 py-3">Submitted</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border)]">
              {rows.map((r) => (
                <tr key={r.id}>
                  <td className="px-4 py-3">
                    {r.rating > 0 ? (
                      <span className="inline-flex items-center gap-1 text-emerald-600"><ThumbsUp className="h-3.5 w-3.5" /> +1</span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-rose-600"><ThumbsDown className="h-3.5 w-3.5" /> -1</span>
                    )}
                  </td>
                  <td className="px-4 py-3 font-mono">{r.category}</td>
                  <td className="px-4 py-3">{r.comment || "—"}</td>
                  <td className="px-4 py-3 text-[var(--text-muted)]">{new Date(r.created_at).toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
