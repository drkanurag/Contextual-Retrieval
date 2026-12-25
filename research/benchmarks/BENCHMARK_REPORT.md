# Measured Contextual Retrieval Benchmark Report

- **Timestamp (UTC):** 2026-12-25T17:00:56.610107+00:00
- **Dataset:** `contextual-retrieval-reference-benchmark` v1.0.0 (sha256=`121b15161eba`, 10 docs, 28 chunks, 15 answerable + 3 unanswerable queries)
- **Source Revision:** `23081a4` (dirty=`False`)
- **Top-K:** 5 | **Index Build Time:** 313.84 ms
- **Providers:** embedding=`local-hashed-ngram-v1`, contextualizer=`local-extractive-v1`, reranker=`local-lexical-semantic-reranker-v1`, generator=`local-grounded-synthesizer-v1`

> **Disclosure:** Measured using zero-API deterministic local providers (local-hashed-ngram-v1, local-extractive-v1, local-lexical-semantic-reranker-v1) on the project's bundled evaluation dataset. Neural models (e.g., BGE-M3, Voyage Context, BGE Reranker) are expected to differ significantly on deep semantic paraphrase tasks.

| Exp | Configuration | P@5 | R@5 | Hit@5 | MRR (95% CI) | NDCG@5 | MAP | Fail Rate | P50 (ms) | P95 (ms) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| A | Traditional Dense RAG | 0.2400 | 1.0000 | 1.0000 | 0.9167 [0.783, 1.000] | 0.9334 | 0.9056 | 0.0000 | 4.60 | 12.47 |
| B | Standard BM25 | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 1.0000 | 1.0000 | 0.0000 | 1.43 | 1.88 |
| C | Traditional Hybrid (RRF) | 0.2400 | 1.0000 | 1.0000 | 0.9667 [0.900, 1.000] | 0.9754 | 0.9667 | 0.0000 | 5.56 | 11.65 |
| D | Traditional Hybrid + Rerank | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 1.0000 | 1.0000 | 0.0000 | 9.74 | 11.61 |
| E | Contextual Embeddings | 0.2133 | 0.9333 | 0.9333 | 0.9000 [0.733, 1.000] | 0.9034 | 0.8889 | 0.0667 | 4.13 | 5.41 |
| F | Contextual BM25 | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 1.0000 | 1.0000 | 0.0000 | 1.78 | 2.32 |
| G | Contextual Hybrid (RRF) | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 0.9946 | 0.9889 | 0.0000 | 5.15 | 8.50 |
| H | Contextual Hybrid + Rerank | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 1.0000 | 1.0000 | 0.0000 | 13.11 | 14.22 |

## Grounding & Abstention Checks (Final Pipeline H)
- **Citation Validation Acceptance Rate:** 0.9565
- **Unanswerable Query Abstention Accuracy:** 1.0
- **Recorded Retrieval Failure Cases:** 1

## Reproduce
```bash
backend/.venv/Scripts/python.exe scripts/run_benchmarks.py
```
