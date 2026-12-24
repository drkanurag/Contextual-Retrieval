# Contributing Guide

Thank you for contributing to the Contextual Retrieval AI Platform.

## Development Workflow
1. Fork or branch from `main`.
2. Keep changes scoped to the relevant module boundary (`parsing/`, `chunking/`, `contextualization/`, `embeddings/`, `indexing/`, `retrieval/`, `reranking/`, `generation/`, `citations/`, `evaluation/`, `security/`).
3. Never hardcode secrets, API keys, or fabricated benchmark figures.
4. Never weaken authorization checks or tests to make CI pass.

## Required Checks Before Opening a Pull Request
- **Backend:** `ruff check app tests` and `pytest -v` must pass.
- **Frontend:** `npm run typecheck`, `npm test`, and `npm run build` must pass.
- **Benchmarks:** If modifying parsing, chunking, contextualization, indexing, RRF, or reranking, run `scripts/run_benchmarks.py` and document measured before/after deltas.
- **Documentation:** Update `docs/IMPLEMENTATION_TRACKER.md`, `CHANGELOG.md`, and relevant ADRs for architectural changes.
