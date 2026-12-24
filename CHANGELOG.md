# Changelog

All notable changes to the Contextual Retrieval AI Platform are documented in this file.

## [1.0.0] - 2026-12-25
### Added
- Product, business, software, and technical specifications (`docs/PRD_BRD_SRS_TRD.md`), architecture diagrams (`docs/ARCHITECTURE.md`), STRIDE threat model (`docs/THREAT_MODEL_AND_SECURITY.md`), ADRs 001–007 (`docs/ADR.md`), and implementation tracker.
- Modular FastAPI backend with normalized SQLAlchemy 2.0 ORM (28+ tables), Alembic setup, and PostgreSQL 16 `pgvector` RLS SQL script.
- Security layer: PBKDF2-SHA256 hashing, HS256 JWT auth, RBAC, pre-retrieval tenant & document ACL enforcement, upload validation & zip-bomb guards, SSRF guard, PII redactor, prompt-injection detector, audit trail, rate limiter, and HTTP security headers.
- Multi-format document parsing (`PDF`, `DOCX`, `PPTX`, `XLSX`, `CSV`, `JSON`, `XML`, `HTML`, `MD`, `TXT`) with quality reports and Unicode normalization.
- 12 configurable chunking strategies with deterministic SHA-256 `create_chunk_id`.
- Prompt-versioned Contextual Enrichment Engine with structured JSON output, grounding verification, caching, and separate storage of `original_text`, `generated_context`, and `contextualized_text`.
- Interchangeable embedding, contextualizer, reranker, and LLM provider protocols with zero-API deterministic local defaults and opt-in Voyage/Cohere/OpenAI-compatible/Ollama/SentenceTransformers adapters.
- Synchronized Standard & Contextual BM25 inverted indexes and vector indexes with atomic revision activation on ingestion.
- Query understanding engine, parallel hybrid retrieval, deterministic Weighted RRF, cross-scorer reranking with MMR diversity & timeout fallback.
- Evidence-grounded answer generation with SSE streaming, strict citation validator, conflict detection, and explicit `INSUFFICIENT_EVIDENCE` abstention.
- Feature-flagged Knowledge Graph (entity/relation extraction, BFS traversal) and allowlisted read-only SQL / Industrial Intelligence module.
- Reproducible evaluation harness (P@K, R@K, Hit@K, MRR + bootstrap CI, NDCG@K, MAP, latency percentiles, citation & abstention accuracy) and A–G ablation runner (`scripts/run_benchmarks.py`).
- Next.js App Router frontend with dark/light themes, WCAG 2.2 AA practices, and 12 routes covering dashboard, streaming chat, hybrid search, documents, chunk preview, pipeline monitor, knowledge graph, evaluations, feedback, monitoring, admin/SQL, and auth.
- Dockerfiles, `docker-compose.yml` (with optional monitoring profile), Prometheus config, GitHub Actions CI workflow, and SHA-256 verified backup/restore script.
