# Implementation Tracker

Status legend:
- `[x]` Implemented and verified (tests/build/run completed)
- `[~]` Implemented (adapter or partial verification; external service not connected)
- `[ ]` Planned / not yet implemented

## Phase Checklist

### Phase 1: Requirements, Architecture, Threat Model & Tracker
- [x] Workspace inspection & tool version check (Python 3.13.9, uv 0.12.9, Node 24.22.1, Docker 29.10.1)
- [x] PRD, BRD, SRS, TRD, personas, journeys, risk register, cost estimates, data governance (`docs/PRD_BRD_SRS_TRD.md`)
- [x] HLD, LLD, ERD, DFD, Sequence, Deployment diagrams (`docs/ARCHITECTURE.md`)
- [x] STRIDE threat model, AI security, DR plan (`docs/THREAT_MODEL_AND_SECURITY.md`)
- [x] ADRs 001–007 (`docs/ADR.md`)
- [x] `.env.example`, `.gitignore`, `LICENSE`

### Phase 2: Database Architecture, Auth, Config & Core
- [x] `backend/pyproject.toml` & `.venv` setup with `uv`
- [x] Pydantic Settings & feature flags (`backend/app/config/settings.py`)
- [x] SQLAlchemy 2.0 async ORM (28+ normalized tables in `backend/app/models/entities.py`)
- [x] Alembic config (`alembic.ini`, `migrations/env.py`) + PostgreSQL 16 `pgvector` RLS SQL (`migrations/postgresql_rls.sql`)
- [x] Auth (PBKDF2-SHA256, HS256 JWT, RBAC, tenant isolation, audit logs)
- [x] Permission- and version-aware LRU/TTL cache (`MemoryTTLCache`)
- [~] `RedisCacheAdapter` (implemented; requires live Redis service to verify end-to-end)
- [x] Structured JSON logging with correlation IDs & secret redaction

### Phase 3: Document Upload, Ingestion, Parsing & Versioning
- [x] `LocalFileStorage` path-jailed object storage
- [~] `S3ObjectStorage` adapter (implemented; requires live MinIO/S3 to verify)
- [x] Upload validation (MIME, extension allowlist, size cap, archive-bomb protection, SHA-256)
- [x] Multi-format parsers (TXT, MD, HTML, JSON, XML, CSV, XLSX, PDF, DOCX, PPTX) + Unicode normalization + quality report + optional PII redaction
- [ ] Multimodal OCR (Tesseract/Docling) behind `FEATURE_MULTIMODAL_OCR=false`
- [x] Lifecycle state machine (`UPLOADED` → `VALIDATING` → `PARSING` → `CHUNKING` → `CONTEXTUALIZING` → `EMBEDDING` → `INDEXING` → `READY | FAILED | CANCELLED`)
- [x] Idempotency, retries, DLQ (`ingestion_failures`), cancellation, atomic revision swap

### Phase 4: Chunking, Deterministic IDs & Contextual Enrichment
- [x] 12 configurable chunking strategies verified by parametrized pytest
- [x] Deterministic `create_chunk_id` SHA-256 identity
- [x] Prompt-versioned Contextual Enrichment engine (structured JSON, untrusted-data framing, grounding validation, caching, token/cost tracking)
- [x] Separate storage of `original_text`, `generated_context`, `contextualized_text`

### Phase 5: Embeddings, Vector Index & Contextual BM25
- [x] `EmbeddingProvider` + `ContextualEmbeddingProvider` protocols
- [x] `LocalHashedEmbeddingProvider` deterministic zero-API provider
- [~] Neural/cloud adapters (`SentenceTransformersProvider`, `VoyageContextualEmbeddingAdapter`, `OpenAICompatibleEmbeddingProvider`) implemented; not verified against live paid APIs/GPU
- [x] Cosine/dot/L2 vector index (`InMemoryVectorIndex`) + pgvector HNSW SQL comments
- [x] Standard BM25 & Contextual BM25 inverted indexes with exact-ID preservation

### Phase 6: Query Processing, Hybrid Retrieval, RRF & Reranking
- [x] Query normalization, NER, 8-way intent classification, safe follow-up rewriting, prompt-injection detection
- [x] Authorization-scoped parallel hybrid retrieval
- [x] Deterministic Weighted Reciprocal Rank Fusion (`reciprocal_rank_fusion`)
- [x] `LocalCrossScorerReranker` + MMR diversity + timeout fallback
- [~] `CohereRerankerAdapter` implemented; requires `COHERE_API_KEY` to verify

### Phase 7: Grounded Generation, Citations, Streaming & Feedback
- [x] Token-budgeted context assembly favoring `original_text` + conflict detection
- [x] `LocalGroundedSynthesizer` deterministic zero-API generator
- [~] `OpenAICompatibleLLM` & `OllamaLLM` adapters implemented; require external endpoints to verify
- [x] Strict citation validator (`source_id`, `document_id`, `document_version`, excerpt check)
- [x] Evidence states (`SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONFLICTING_EVIDENCE`, `INSUFFICIENT_EVIDENCE`)
- [x] Conversations, multi-turn history, SSE streaming, feedback API

### Phase 8: Frontend (Next.js App Router + TypeScript + Tailwind)
- [x] Design system, responsive shell, dark/light theme, WCAG 2.2 AA practices
- [x] 12 routes implemented (login, dashboard, chat, search, documents, documents/[id], pipeline, knowledge-graph, evaluations, feedback, monitoring, admin)
- [x] Frontend `tsc --noEmit`, Vitest unit tests, and `next build` (14/14 routes) passed

### Phase 9: Evaluation Datasets & Ablation Experiments (A–G)
- [x] Synthetic reference dataset (`research/evaluation_datasets/benchmark_corpus.json`)
- [x] Full metrics suite (P@K, R@K, Hit@K, MRR + 95% bootstrap CI, NDCG@K, MAP, failure rate, citation accuracy, abstention accuracy, P50/P95/P99 latency)
- [x] Reproducible benchmark runner (`scripts/run_benchmarks.py`) & saved results (`research/benchmarks/BENCHMARK_REPORT.md`)

### Phase 10: Security Hardening, Caching & Performance
- [x] Security headers & CSP middleware, rate limiting, correlation IDs
- [x] Cross-tenant isolation, permission-revocation & cache invalidation, and document-deletion propagation tests passed

### Phase 11: Optional Advanced Modules
- [x] Tenant-isolated Knowledge Graph (extraction, provenance, BFS multi-hop, SVG explorer UI)
- [x] Allowlisted read-only SQL & Industrial Intelligence (assets, alarms, chattering alarms, maintenance history, deterministic SQL KPIs)

### Phase 12: Testing, CI/CD, Deployment, Monitoring & DR
- [x] Backend `pytest` (28/28 passed) + `ruff` (All checks passed)
- [x] Dockerfiles, `docker-compose.yml`, Prometheus config, GitHub Actions CI workflow
- [x] SHA-256 verified backup/restore drill executed cleanly (`scripts/backup_and_restore.py`)
- [ ] Playwright E2E browser suite & Locust/k6 load testing (planned)
- [ ] Live `docker compose up` smoke test (Dockerfiles/compose written; not executed in this turn)

### Phase 13: Final Documentation & Delivery Report
- [x] `README.md`, `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `LICENSE`
- [x] Reproducibility verification & final delivery report
