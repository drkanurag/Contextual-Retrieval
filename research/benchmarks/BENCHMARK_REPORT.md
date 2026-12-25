# Measured Contextual Retrieval Benchmark Report

- **Timestamp (UTC):** 2026-12-25T13:22:28.758975+00:00
- **Dataset:** `contextual-retrieval-reference-benchmark` v1.0.0 (10 docs, 28 chunks, 15 answerable + 3 unanswerable queries)
- **Top-K:** 5 | **Index Build Time:** 98.31 ms
- **Providers:** embedding=`local-hashed-ngram-v1`, contextualizer=`local-extractive-v1`, reranker=`local-lexical-semantic-reranker-v1`, generator=`local-grounded-synthesizer-v1`

> **Disclosure:** Measured using zero-API deterministic local providers (local-hashed-ngram-v1, local-extractive-v1, local-lexical-semantic-reranker-v1) on the project's bundled evaluation dataset. Neural models (e.g., BGE-M3, Voyage Context, BGE Reranker) are expected to differ significantly on deep semantic paraphrase tasks.

| Exp | Configuration | P@5 | R@5 | Hit@5 | MRR (95% CI) | NDCG@5 | MAP | Fail Rate | P50 (ms) | P95 (ms) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| A | Traditional Dense RAG | 0.2400 | 1.0000 | 1.0000 | 0.9167 [0.783, 1.000] | 0.9334 | 0.9056 | 0.0000 | 2.51 | 3.53 |
| B | Standard BM25 | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 1.0000 | 1.0000 | 0.0000 | 0.79 | 1.12 |
| C | Traditional Hybrid (RRF) | 0.2400 | 1.0000 | 1.0000 | 0.9667 [0.900, 1.000] | 0.9754 | 0.9667 | 0.0000 | 2.39 | 2.94 |
| D | Traditional Hybrid + Rerank | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 1.0000 | 1.0000 | 0.0000 | 4.46 | 5.32 |
| E | Contextual Embeddings | 0.2133 | 0.9333 | 0.9333 | 0.9000 [0.733, 1.000] | 0.9034 | 0.8889 | 0.0667 | 1.94 | 2.46 |
| F | Contextual BM25 | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 1.0000 | 1.0000 | 0.0000 | 0.70 | 1.00 |
| G | Contextual Hybrid (RRF) | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 0.9946 | 0.9889 | 0.0000 | 2.21 | 2.65 |
| H | Contextual Hybrid + Rerank | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 1.0000 | 1.0000 | 0.0000 | 5.92 | 7.16 |

## Grounding & Abstention Checks (Final Pipeline H)
- **Citation Validation Accuracy:** 0.913
- **Unanswerable Query Abstention Accuracy:** 1.0
- **Recorded Retrieval Failure Cases:** 1

## Reproduce
```bash
backend/.venv/Scripts/python.exe scripts/run_benchmarks.py
```
