# Product, Business, Software, and Technical Requirements Document

**Project:** Contextual Retrieval AI Platform  
**Status:** Active Implementation (v1.0.0)  
**Scope:** Domain-independent Contextual Retrieval-Augmented Generation (RAG) platform with optional industrial intelligence, knowledge graph, and structured SQL retrieval extensions.

---

## 1. Business Requirements Document (BRD)

### 1.1 Business Problem
Conventional RAG pipelines split documents into isolated chunks and embed them without document-level or section-level context. As a result, chunks containing pronouns, resolved acronyms, table rows, equipment tags, or relative dates ("in Q3", "it fails above 85°C", "per Section 4.2") lose meaning and fail to retrieve accurately—especially for exact-identifier queries, cross-document comparisons, and conflicting-policy checks. Moreover, basic prototypes rarely enforce pre-retrieval tenant/document authorization, fail to distinguish generated indexing aids from original documentary evidence, and lack reproducible evaluation harnesses.

### 1.2 Business Objectives
1. Reduce retrieval failure rates relative to traditional dense-only and standard BM25 baselines via Contextual Embeddings + Contextual BM25 + Weighted Reciprocal Rank Fusion + Reranking.
2. Ensure **100% pre-retrieval authorization enforcement** so unauthorized users never see candidate IDs, scores, snippets, or cached answers.
3. Provide verifiable, click-through, version-locked source citations and explicit `INSUFFICIENT_EVIDENCE` / `CONFLICTING_EVIDENCE` abstention states.
4. Enable reproducible, zero-paid-API local deployment for evaluation and development, while keeping embedding, contextualization, reranking, vector store, search, and LLM providers strictly interchangeable.
5. Support domain-agnostic deployment by default with opt-in feature flags for Knowledge Graph, Structured SQL analytics, and Industrial Intelligence (SOPs, alarms, assets, maintenance logs).

### 1.3 Business KPIs
- **Retrieval Quality Delta:** Measurable improvement in MRR, Recall@5, and NDCG@10 of Contextual Hybrid + Rerank over Traditional Dense RAG on the held-out benchmark corpus (measured empirically—never fabricated).
- **Citation Integrity Rate:** 100% of returned citations pass automated authorization, existence, and version verification checks.
- **Unauthorized Leakage Count:** 0 cross-tenant or cross-permission candidate/answer exposures across security test suites.
- **Ingestion Reliability:** Atomic revision swaps prevent partially indexed documents from entering `READY` state (0 partial-read exposures).
- **Mean Time to Inspect Evidence:** Users can jump from any cited claim to the exact source chunk and original excerpt in 1 click.

---

## 2. Product Requirements Document (PRD)

### 2.1 Target User Personas
| Persona | Role | Primary Goals | Key Pain Points |
| :--- | :--- | :--- | :--- |
| **Research / Domain Analyst** | Standard User (`analyst`) | Ask complex questions across uploaded documents, compare clauses, verify exact quotes, flag conflicting claims | Hallucinated answers, unlinked quotes, missing exact IDs |
| **Knowledge Manager / Ops Lead** | Editor (`editor`) | Upload/version documents, monitor ingestion stages, manage permissions, review user feedback | Silent parsing failures, stale deleted versions leaking into answers |
| **ML / Retrieval Engineer** | Researcher (`researcher` / `admin`) | Run A/B ablations (A–H), inspect dense vs BM25 vs RRF vs reranked rankings, tune chunking/weights | Unreproducible notebooks, no held-out evaluation split |
| **Platform / Security Admin** | Administrator (`admin`) | Enforce RBAC/tenant isolation, review audit logs, monitor latency/errors/cache hit rates, manage model/prompt registries | Prompt injection, PII leakage, opaque LLM spend |

### 2.2 Core User Journeys
1. **Upload & Monitor:** Drag-and-drop PDF/DOCX/PPTX/XLSX/CSV/JSON/XML/MD/HTML/TXT → MIME/size/archive validation → live pipeline monitor (`UPLOADED` → `VALIDATING` → `PARSING` → `CHUNKING` → `CONTEXTUALIZING` → `EMBEDDING` → `INDEXING` → `READY`).
2. **Search & Inspect:** Run Hybrid Search → inspect dense rank, BM25 rank, RRF fused score, and reranked score side-by-side (authorized candidates only).
3. **Ask & Follow Up:** Conversational multi-turn Q&A with SSE streaming, inline clickable `[S1]` citations, evidence status badge (`SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONFLICTING_EVIDENCE`, `INSUFFICIENT_EVIDENCE`), stop/regenerate/copy, and feedback controls.
4. **Compare & Detect Conflicts:** Multi-document reasoning highlighting contradictory claims across versions or sources.
5. **Structured & Graph Queries:** Query exact counts/timelines via allowlisted read-only SQL (e.g., industrial alarm events) and explore source-grounded entity relationships via the Knowledge Graph explorer.
6. **Evaluate & Govern:** Run reproducible evaluations comparing configurations A–H on held-out datasets, export JSON/CSV reports, inspect failed queries, manage document versions/permissions/deletions, and audit logs.

### 2.3 Product Roadmap
- **Phase 1 (Current v1.0):** Core modular monolith, RBAC/tenant isolation, multi-format parsing, 12 chunking strategies, deterministic SHA-256 chunk IDs, Contextual Enrichment with grounding check, Contextual BM25 + dense vector index, Weighted RRF, cross-scorer reranking + MMR, grounded generation + citation validator, SSE streaming, full 12-page Next.js UI, evaluation harness (configs A–H), feature-flagged KG & structured SQL/industrial module, Docker Compose + CI + observability.
- **Phase 2:** Live PostgreSQL `pgvector` HNSW tuning + OpenSearch distributed BM25 + Redis/arq distributed worker pool + BGE-M3 / Voyage Context / Cohere Rerank benchmark validation on domain corpora + Playwright E2E suite.
- **Phase 3:** OCR pipeline with Docling/Tesseract for scanned engineering drawings, multimodal table/diagram VLM indexing, automated drift alerts, and Kubernetes Helm charts if workload requires.

---

## 3. Software Requirements Specification (SRS)

### 3.1 Functional Requirements (FR)
- **FR-01 Auth & RBAC:** Secure login/registration, salted password hashing (PBKDF2-SHA256), signed HS256 JWT tokens, roles (`admin`, `editor`, `analyst`, `viewer`), tenant isolation derived exclusively server-side.
- **FR-02 Document Management:** Upload, list, filter, preview, version history, permission assignment (role/user/visibility), safe reindex, atomic deletion propagating to chunks, embeddings, BM25 index, graph edges, and caches.
- **FR-03 Ingestion Pipeline:** Explicit lifecycle state machine (`UPLOADED`, `VALIDATING`, `PARSING`, `CHUNKING`, `CONTEXTUALIZING`, `EMBEDDING`, `INDEXING`, `READY`, `FAILED`, `CANCELLED`), idempotent SHA-256 deduplication, retry/DLQ (`ingestion_failures`), cancellation support, atomic version swap.
- **FR-04 Parsing & Preprocessing:** Extract text, headings, sections, pages, tables, Unicode normalization, boilerplate/duplicate line cleanup, language detection, optional PII redaction, corrupted-file quarantine.
- **FR-05 Chunking Engine:** Support 12 configurable strategies (`fixed_length`, `token_based`, `sentence_based`, `paragraph_based`, `recursive_character`, `semantic`, `hierarchical`, `sliding_window`, `overlapping`, `parent_child`, `structure_aware`, `late_chunking`). Deterministic `create_chunk_id` SHA-256 identity.
- **FR-06 Contextual Enrichment:** Separate `original_text`, `generated_context`, and `contextualized_text`. Strict JSON output schema (`contextual_summary`, `relevant_entities`, `source_references`, `insufficient_context`), prompt versioning, untrusted-data framing, grounding validation, caching, batch processing, token/cost accounting.
- **FR-07 Embeddings & Indexing:** Model-agnostic `EmbeddingProvider` + `ContextualEmbeddingProvider` protocols; dimension validation; L2 normalization; model-version isolation; cosine/dot/L2 similarity; Standard & Contextual BM25 with exact-identifier preservation.
- **FR-08 Query Processing:** Normalization, NER (IDs, dates, acronyms, quantities), 8-way intent classification, safe intent-preserving rewriting/expansion, multi-query decomposition, conversational follow-up reformulation, prompt-injection detection.
- **FR-09 Hybrid Retrieval & Reranking:** Authorization-scoped parallel dense + BM25 retrieval, Weighted RRF (`k=60` default, configurable), cross-scorer/cross-encoder reranking, MMR diversity, near-duplicate filtering, timeout fallback.
- **FR-10 Grounded Generation & Citations:** Token-budgeted context assembly favoring original passages, conflict detection, structured response (`answer`, `citations`, `evidence_status`, `conflicting_evidence`, `limitations`), strict citation validator, SSE streaming, conversation persistence, user feedback.
- **FR-11 Evaluation & Benchmarking:** Dev/held-out datasets, metrics (`Precision@K`, `Recall@K`, `Hit Rate@K`, `MRR`, `NDCG@K`, `MAP`, failure rate, citation accuracy/completeness, faithfulness/groundedness, abstention quality, P50/P95/P99 latency, bootstrap CIs), experiment comparison A–H, report export.
- **FR-12 Advanced Optional Modules:** Feature-flagged tenant-isolated Knowledge Graph (entity/relation extraction, provenance, BFS/DFS multi-hop) and Read-Only Allowlisted SQL / Industrial Intelligence module (alarms, assets, maintenance logs, exact SQL KPIs).

### 3.2 Non-Functional Requirements (NFR)
- **NFR-01 Security:** Pre-retrieval authorization, fail-closed permission checks, input validation, upload sanitization, archive-bomb & SSRF guards, prompt-injection sandboxing, CSP/security headers, secret externalization, audit logging.
- **NFR-02 Reliability:** Idempotent ingestion, transactional revision activation, graceful provider fallback (reranker timeout falls back to RRF), health/readiness probes.
- **NFR-03 Performance:** Async FastAPI I/O, parallel retrieval branches, permission- & version-aware caching, bounded concurrency, batch embedding/contextualization.
- **NFR-04 Accessibility & UX:** Responsive layout, WCAG 2.2 AA contrast targets, keyboard navigation, ARIA labels, reduced-motion CSS support, light/dark themes, empty/loading/error states.
- **NFR-05 Observability:** JSON structured logs with correlation IDs (no secrets/full raw docs logged), Prometheus `/metrics`, OpenTelemetry hook, model/prompt/index registries.
- **NFR-06 Reproducibility:** Deterministic local providers & seeded evaluation scripts; pinned dependency manifests; documented environment variables.

### 3.3 Measurable Engineering Success Criteria
- Zero failing unit/integration/security tests in CI.
- 100% pass rate on cross-tenant leakage tests, revoked-permission cache tests, and document-deletion propagation tests.
- Deterministic RRF ordering verified on edge cases (empty lists, duplicates, invalid weights, varying weights).
- Reproducible benchmark report committed with exact dataset ID, timestamp, hardware/runtime notes, and zero fabricated metrics.

---

## 4. Technical Requirements Document (TRD)

- **Backend:** Python 3.13+, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), Alembic, NumPy, pypdf/PyMuPDF (optional), python-docx/pptx/openpyxl (optional XML-zip stdlib fallbacks included).
- **Frontend:** Next.js (App Router), React, TypeScript, Tailwind CSS, TanStack Query, Lucide React, Recharts.
- **Storage:** SQLite (`aiosqlite`) default zero-dependency local mode; PostgreSQL 16 + `pgvector` + Row-Level Security for Docker/production. Local filesystem or S3/MinIO object storage. Memory or Redis cache.
- **Search:** Built-in BM25Okapi inverted index with exact-identifier preservation; optional OpenSearch adapter for horizontal scale.
- **Evaluation:** Built-in pure-Python metrics engine (zero paid API required) + documented optional RAGAS/DeepEval integration points.

### 4.1 Use-Case Overview
```mermaid
flowchart LR
    Analyst(["Research Analyst"])
    Editor(["Knowledge Manager"])
    ML(["ML / Retrieval Engineer"])
    Admin(["Security / Platform Admin"])

    subgraph Platform["Contextual Retrieval AI Platform"]
        UC1["Ask Grounded Question & Stream Answer"]
        UC2["Inspect Citations & Original Excerpt"]
        UC3["Hybrid Search & Score Breakdown"]
        UC4["Upload, Version & Reindex Documents"]
        UC5["Manage Permissions & Delete Docs"]
        UC6["Run Ablation Benchmarks A-H"]
        UC7["Explore KG & Structured SQL"]
        UC8["Monitor Health, Audits & Registries"]
    end

    Analyst --> UC1
    Analyst --> UC2
    Analyst --> UC3
    Analyst --> UC7
    Editor --> UC4
    Editor --> UC5
    ML --> UC6
    ML --> UC3
    Admin --> UC5
    Admin --> UC8
```

---

## 5. Risk Register

| ID | Risk | Severity | Likelihood | Mitigation |
| :--- | :--- | :--- | :--- | :--- |
| R1 | Cross-tenant or revoked-permission data leakage via vector/BM25/cache | Critical | Medium | Pre-retrieval auth filtering, permission_version in cache keys, fail-closed checks, automated leakage tests |
| R2 | Indirect prompt injection embedded in uploaded documents | High | High | Treat passages strictly as untrusted data, delimiter framing, injection pattern scoring, citation validation, no autonomous tool execution |
| R3 | Hallucinated contextual summaries polluting index | High | Medium | Structured JSON validation, source-reference grounding check, `insufficient_context` flag, keep `original_text` strictly separate for generation & citation |
| R4 | Partial document index appearing as `READY` | High | Medium | Versioned atomic activation transaction; inactive revisions hidden from retrieval until all stages succeed |
| R5 | Archive bomb / oversized upload DoS | High | Medium | File size caps, extension/MIME checks, zip decompression ratio & entry count limits, parser timeouts |
| R6 | External LLM/embedding outage or API cost spike | Medium | Medium | Provider abstraction, circuit-breaking/fallback, token/cost tracking, deterministic local fallback mode |
| R7 | Benchmark overfitting / data leakage between dev & test | Medium | Medium | Explicit split metadata (`dev` vs `test`), duplicate query/doc checks, disclose synthetic benchmark scope |

---

## 6. Technical Feasibility & Cost Estimates (Planning Ranges)

> [!NOTE]
> The figures below are **planning estimates** based on typical cloud list-price tiers (not live quotes or billed usage). Local zero-API mode incurs \$0 in API fees.

### 6.1 Infrastructure Estimate (Small Production Team: ~10k docs, ~100k chunks, ~50k queries/month)
| Component | Local / Dev | Production Starter (Estimated/Month) |
| :--- | :--- | :--- |
| App Backend + Worker (2–4 vCPU, 8 GB RAM) | \$0 (Docker/local) | \$60–\$140 |
| Frontend (Next.js container) | \$0 (local) | \$20–\$50 |
| PostgreSQL + pgvector (managed, 50–100 GB SSD) | \$0 (SQLite/Docker) | \$60–\$180 |
| Redis (1–2 GB managed) | \$0 (in-memory) | \$15–\$40 |
| S3-compatible Object Storage (50 GB) | \$0 (local disk) | \$5–\$15 |
| Monitoring (Prometheus/Grafana self-hosted) | \$0 (Docker) | \$20–\$50 |
| **Total Infra Estimate** | **\$0** | **~\$180–\$475 / month** |

### 6.2 Model Inference Estimate (Planning Assumptions Only)
- **Zero-API Local Mode (`local_hashed` + `local_extractive` + `local_grounded`):** \$0/month (CPU only; suitable for CI, verification, and structural prototyping—lower semantic accuracy than neural models).
- **Self-Hosted Open Models (BGE-M3 + BGE-Reranker + local LLM on 1x L4/A10G GPU):** ~\$250–\$700/month GPU compute.
- **Cloud API Mode (50k queries/month @ ~2k input + 400 output tokens):** varies widely by selected provider/tier; prompt caching reduces contextualization ingestion costs on repeated document prefixes.

---

## 7. Data Governance Requirements
- **Ownership & Tenant Isolation:** Every document, chunk, embedding, job, conversation, citation, feedback item, and audit record is scoped by `tenant_id`.
- **Lineage & Provenance:** Every chunk records `document_id`, `document_version`, `source_id`, `section_heading`, `page_number`, `character_start/end`, `content_hash`, `embedding_model_version`, and `contextualization_model_version`.
- **Retention & Deletion:** Deleting a document cascades to versions, chunks, embeddings, contextual metadata, BM25 entries, knowledge graph edges derived solely from that document, object storage blobs, and invalidates affected cache keys.
- **Sensitive Data:** Configurable regex-based PII detection/redaction (`ENABLE_PII_REDACTION`) for emails, phone numbers, SSNs, credit-card-like tokens, and API key patterns.
