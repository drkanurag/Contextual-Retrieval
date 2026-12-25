"""Reproducible Contextual Retrieval Ablation Benchmark Runner (Experiments A-H).

Usage:
    python scripts/run_benchmarks.py
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.evaluation.metrics import CorpusDoc, EvalItem, run_ablation_benchmark  # noqa: E402


async def main() -> None:
    dataset_path = ROOT / "research" / "evaluation_datasets" / "benchmark_corpus.json"
    raw_bytes = dataset_path.read_bytes()
    raw = json.loads(raw_bytes.decode("utf-8"))
    corpus = [CorpusDoc(doc_id=d["doc_id"], title=d["title"], content=d["content"]) for d in raw["documents"]]
    items = [
        EvalItem(
            query_id=q["query_id"],
            query=q["query"],
            relevant_doc_ids=q.get("relevant_doc_ids", []),
            category=q.get("category", "general"),
            difficulty=q.get("difficulty", "medium"),
            answerable=q.get("answerable", True),
        )
        for q in raw["queries"]
    ]

    report = await run_ablation_benchmark(corpus=corpus, eval_items=items, top_k=5, chunk_size=380, chunk_overlap=48)
    report["timestamp_utc"] = datetime.now(UTC).isoformat()
    report["dataset_name"] = raw["dataset_name"]
    report["dataset_version"] = raw["version"]
    report["dataset_sha256"] = hashlib.sha256(raw_bytes).hexdigest()

    out_dir = ROOT / "research" / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "latest_benchmark_results.json"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Write Markdown summary table
    lines = [
        "# Measured Contextual Retrieval Benchmark Report",
        "",
        f"- **Timestamp (UTC):** {report['timestamp_utc']}",
        f"- **Dataset:** `{report['dataset_name']}` v{report['dataset_version']} (sha256=`{report['dataset_sha256'][:12]}`, {report['corpus_doc_count']} docs, {report['total_chunks_indexed']} chunks, {report['answerable_query_count']} answerable + {report['unanswerable_query_count']} unanswerable queries)",
        f"- **Source Revision:** `{report.get('git_commit', 'unknown')}` (dirty=`{report.get('git_dirty', False)}`)",
        f"- **Top-K:** {report['top_k']} | **Index Build Time:** {report['index_build_time_ms']} ms",
        f"- **Providers:** embedding=`{report['models']['embedding']}`, contextualizer=`{report['models']['contextualizer']}`, reranker=`{report['models']['reranker']}`, generator=`{report['models']['generator']}`",
        "",
        f"> **Disclosure:** {report['disclosure']}",
        "",
        "| Exp | Configuration | P@5 | R@5 | Hit@5 | MRR (95% CI) | NDCG@5 | MAP | Fail Rate | P50 (ms) | P95 (ms) |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for row in report["experiments"]:
        ci = row["mrr_ci95"]
        lines.append(
            f"| {row['code']} | {row['label']} | {row['precision_at_k']:.4f} | {row['recall_at_k']:.4f} | "
            f"{row['hit_rate_at_k']:.4f} | {row['mrr']:.4f} [{ci[0]:.3f}, {ci[1]:.3f}] | "
            f"{row['ndcg_at_k']:.4f} | {row['map']:.4f} | {row['retrieval_failure_rate']:.4f} | "
            f"{row['latency_p50_ms']:.2f} | {row['latency_p95_ms']:.2f} |"
        )
    last = report["experiments"][-1]
    lines.extend([
        "",
        "## Grounding & Abstention Checks (Final Pipeline H)",
        f"- **Citation Validation Acceptance Rate:** {last['citation_validation_acceptance_rate']}",
        f"- **Unanswerable Query Abstention Accuracy:** {last['abstention_accuracy']}",
        f"- **Recorded Retrieval Failure Cases:** {len(report['failure_cases'])}",
        "",
        "## Reproduce",
        "```bash",
        "backend/.venv/Scripts/python.exe scripts/run_benchmarks.py",
        "```",
    ])
    md_path = out_dir / "BENCHMARK_REPORT.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Saved JSON report: {json_path}")
    print(f"Saved Markdown report: {md_path}")


if __name__ == "__main__":
    asyncio.run(main())
