"use client";

import React from "react";
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend } from "recharts";

interface ExperimentPoint {
  code: string;
  mrr: number;
  ndcg_at_k: number;
  recall_at_k: number;
}

export default function EvaluationChart({ data }: { data: ExperimentPoint[] }) {
  return (
    <div className="h-72 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data}>
          <CartesianGrid strokeDasharray="3 3" opacity={0.25} />
          <XAxis dataKey="code" />
          <YAxis domain={[0, 1]} />
          <Tooltip />
          <Legend />
          <Bar dataKey="mrr" name="MRR" fill="#4f46e5" radius={[4, 4, 0, 0]} />
          <Bar dataKey="ndcg_at_k" name="NDCG@K" fill="#10b981" radius={[4, 4, 0, 0]} />
          <Bar dataKey="recall_at_k" name="Recall@K" fill="#f59e0b" radius={[4, 4, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
