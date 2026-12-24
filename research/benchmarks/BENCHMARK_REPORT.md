# Measured Contextual Retrieval Benchmark Report

- **Timestamp (UTC):** 2026-12-24T20:06:24.499670+00:00
- **Dataset:** `contextual-retrieval-reference-benchmark` v1.0.0 (10 docs, 28 chunks, 15 answerable + 3 unanswerable queries)
- **Top-K:** 5 | **Index Build Time:** 268.71 ms
- **Providers:** embedding=`local-hashed-ngram-v1`, contextualizer=`local-extractive-v1`, reranker=`local-lexical-semantic-reranker-v1`, generator=`local-grounded-synthesizer-v1`

> **Disclosure:** Measured using zero-API deterministic local providers (local-hashed-ngram-v1, local-extractive-v1, local-lexical-semantic-reranker-v1) on the project's bundled evaluation dataset. Neural models (e.g., BGE-M3, Voyage Context, BGE Reranker) are expected to differ significantly on deep semantic paraphrase tasks.

| Exp | Configuration | P@5 | R@5 | Hit@5 | MRR (95% CI) | NDCG@5 | MAP | Fail Rate | P50 (ms) | P95 (ms) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| A | Traditional Dense RAG | 0.2267 | 0.9667 | 1.0000 | 0.8833 [0.767, 0.967] | 0.8966 | 0.8667 | 0.0000 | 5.26 | 9.02 |
| B | Standard BM25 | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 1.0000 | 1.0000 | 0.0000 | 1.88 | 2.41 |
| C | Traditional Hybrid (RRF) | 0.2400 | 1.0000 | 1.0000 | 0.9556 [0.867, 1.000] | 0.9613 | 0.9444 | 0.0000 | 6.52 | 6.87 |
| D | Contextual Embeddings | 0.2267 | 0.9667 | 1.0000 | 0.8833 [0.767, 0.967] | 0.8966 | 0.8667 | 0.0000 | 5.06 | 5.43 |
| E | Contextual BM25 | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 1.0000 | 1.0000 | 0.0000 | 1.69 | 2.15 |
| F | Contextual Hybrid (RRF) | 0.2400 | 1.0000 | 1.0000 | 0.9556 [0.867, 1.000] | 0.9613 | 0.9444 | 0.0000 | 6.36 | 6.72 |
| G | Contextual Hybrid + Rerank | 0.2400 | 1.0000 | 1.0000 | 1.0000 [1.000, 1.000] | 1.0000 | 1.0000 | 0.0000 | 15.92 | 18.07 |

## Grounding & Abstention Checks (Final Pipeline G)
- **Citation Validation Accuracy:** 1.0
- **Unanswerable Query Abstention Accuracy:** 1.0
- **Recorded Retrieval Failure Cases:** 0

## Reproduce
```bash
backend/.venv/Scripts/python.exe scripts/run_benchmarks.py
```
