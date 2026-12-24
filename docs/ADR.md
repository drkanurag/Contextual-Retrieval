# Architecture Decision Records (ADRs)

## ADR-001: Modular Monolith Over Microservices
- **Status:** Accepted
- **Context:** Early-stage and mid-scale Contextual Retrieval platforms suffer unnecessary operational complexity, network serialization overhead, and distributed transaction bugs when prematurely split into microservices.
- **Decision:** Implement a cleanly bounded modular monolith in FastAPI with an async ingestion worker interface that can run in-process locally or as a dedicated worker container/queue in production.
- **Consequences:** Single deployable backend, transactional consistency for atomic revision swaps, straightforward local debugging, clear module seams for future extraction.

## ADR-002: Dual-Mode Persistence (SQLite Local + PostgreSQL/pgvector Production)
- **Status:** Accepted
- **Context:** Requirement mandates working local deployment without requiring paid APIs or heavy cloud infrastructure, alongside production-grade PostgreSQL + pgvector + RLS support.
- **Decision:** Use SQLAlchemy 2.0 async ORM with portable column types (`JSON` / `Text` / `DateTime`), defaulting to `sqlite+aiosqlite` locally while shipping PostgreSQL 16 + `pgvector` Docker Compose configuration and `postgresql_rls.sql`.
- **Consequences:** Zero-friction local setup and CI testing; minor dialect differences handled cleanly in migrations and vector-index adapter.

## ADR-003: Separate Storage of `original_text`, `generated_context`, and `contextualized_text`
- **Status:** Accepted
- **Context:** Anthropic's Contextual Retrieval research augments chunks with document-situating context to reduce retrieval misses. However, treating LLM-generated context as authoritative evidence risks compounding hallucinations.
- **Decision:** Persist all three fields separately. Index `contextualized_text` for Contextual BM25 and Contextual Embeddings, while passing strictly `original_text` to answer synthesis and citation verification.
- **Consequences:** Higher retrieval recall for ambiguous chunks without sacrificing documentary evidence fidelity.

## ADR-004: Zero-API Deterministic Local Providers Alongside Pluggable Neural/Cloud Providers
- **Status:** Accepted
- **Context:** Paid API keys (`VOYAGE_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `COHERE_API_KEY`) cannot be assumed present and must never be silently enabled.
- **Decision:** Implement clean Python `Protocol` interfaces for `EmbeddingProvider`, `ContextualEmbeddingProvider`, `ContextualizerProvider`, `RerankerProvider`, and `LLMProvider`. Ship deterministic zero-API local defaults (`local_hashed`, `local_extractive`, `local_cross_scorer`, `local_grounded`) and optional opt-in adapters for `sentence_transformers` (BGE-M3), `voyage`, `jina`, `cohere`, `openai_compatible`, `anthropic`, and `ollama`.
- **Consequences:** 100% reproducible local CI and benchmarks with \$0 cost; clear documentation that local deterministic providers prioritize exact/structural fidelity and are not drop-in equivalents for frontier neural models.

## ADR-005: Pre-Retrieval Authorization Enforcement
- **Status:** Accepted
- **Context:** Post-retrieval or prompt-only permission filtering risks leaking document existence, candidate scores, snippets, or cached answers across tenants.
- **Decision:** Resolve the authorized `document_id` set strictly from authenticated server-side identity *before* Dense search, BM25 search, KG traversal, SQL queries, or cache lookup. Include `permission_version` in every cache key.
- **Consequences:** Fail-closed authorization invariant; slight upfront DB lookup overhead mitigated by lightweight TTL caching keyed by `(tenant_id, user_id, permission_version)`.

## ADR-006: Weighted Reciprocal Rank Fusion (RRF) Over Raw Score Summation
- **Status:** Accepted
- **Context:** Cosine similarities and BM25 scores operate on incompatible scales and distributions.
- **Decision:** Fuse Dense and BM25 rankings using Weighted Reciprocal Rank Fusion (`weight / (k + rank)`, default `k=60`, deterministic tie-break by `str(id)`).
- **Consequences:** Scale-invariant, robust ranking combination with mathematically simple, testable determinism.

## ADR-007: Feature Flags for Advanced RAG, Knowledge Graph & Industrial Modules
- **Status:** Accepted
- **Context:** Advanced capabilities (GraphRAG, structured SQL analytics, industrial alarm intelligence, multimodal OCR) should not complicate or degrade core retrieval unless enabled and validated.
- **Decision:** Gate Knowledge Graph, Structured SQL Retrieval, Industrial Intelligence, Query Rewriting, and OCR behind explicit Pydantic environment flags (`FEATURE_*`).
- **Consequences:** Clean core path, controlled rollout, safe ablation testing.
