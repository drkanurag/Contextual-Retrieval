# Changelog

All notable changes to the Contextual Retrieval AI Platform are documented here.

## [1.1.0] - 2026-12-25 (Investor-Ready Hardening & UX Upgrade)
### Fixed (P0 Release Blockers)
- Regenerated clean `frontend/package-lock.json` without `--legacy-peer-deps`; resolved `picomatch` cleanly to `4.0.7` and removed fallback install from `Dockerfile.frontend`.
- Upgraded `next` from `15.1.3` (`CVE-2025-66478`) to `15.5.31` and applied `postcss@^8.5.23` override (`npm audit --omit=dev` → **0 vulnerabilities**).
- Upgraded `pypdf` (`5.9.0` → `7.4.2`), `pytest` (`8.4.2` → `9.2.0`), and `pytest-asyncio` (`0.26.0` → `1.5.0`) (`pip-audit` 107 → 1 remaining upstream Pillow advisory).
- Hardened `Settings.assert_production_safe()` to fail closed on weak secrets, demo seeding, debug mode, public registration, SQLite, insecure cookies, tenant default visibility, unsafe CORS, default S3 creds, and missing provider API keys.
- Implemented centralized pre-retrieval authorization (`can_read/write/delete/manage`, `can_view/cancel_ingestion_job`, `can_view_conversation`, `can_submit_feedback`, `can_view_retrieval_trace`), removed duplicate-upload disclosure, and added **historical conversation citation re-authorization + answer content redaction**.
- Fixed `run_hybrid_retrieval()` mode routing bug so standard (`dense`/`bm25`/`hybrid`) and contextual (`contextual_*`) modes strictly select their own indexes.
- Replaced 60% word-overlap citation check with exact normalized substring verification; removed silent snippet replacement.
- Replaced hardcoded `localhost:8000` frontend calls with same-origin `/api/v1` proxy rewrites in `next.config.mjs`.
- Added Alembic revision `0001_initial_schema` (with conditional PostgreSQL `pgvector` HNSW + `FORCE ROW LEVEL SECURITY`) and transaction-scoped `set_tenant_context()`.

### Added & Improved (P1 / P2)
- Explicit strict factories for Jina embeddings, Voyage contextual embeddings, BGE-M3, BGE CrossEncoder reranker, Voyage reranker, Cohere reranker, Anthropic contextualizer/LLM, OpenAI-compatible, and Ollama (zero silent fallthrough).
- Document-aware contextualization using previous/next neighbor chunks + bounded `asyncio.Semaphore` parallelism.
- Real parent-child chunk persistence, monotonic section-sliced source offsets, and explicit `UnsupportedFeatureError` on unimplemented `late_chunking`.
- Durable ingestion job schema (`worker_id`, `lease_expires_at`, `available_at`, unique tenant idempotency key, `TransactionalOutboxEvent`), monotonic revision activation guard, and active-revision-aware KG cleanup.
- Real-stage SSE streaming (`stage` → `meta` → `final`/`error`) with zero artificial `asyncio.sleep()` delays, bounded 1 MB chunked upload reader, bounded Prometheus route-template labels, and SQL-aggregated scoped dashboard stats.
- Public investor landing page (`/`), isolated live **Contextual Retrieval Explorer** (`/explorer`), authenticated workspace overview (`/workspace`), upgraded 3-panel Research Chat with request-generation race protection, adaptive pipeline polling, CSS motion tokens with `prefers-reduced-motion`, and consistent SQLite online backup API.
- Added standalone `scripts/seed_demo.py`, `frontend/.dockerignore`, `backend/.dockerignore`, `frontend/public/.gitkeep`, and strict `local`/`production` Docker Compose profiles.

## [1.0.0] - 2026-12-25
- Initial platform release.
