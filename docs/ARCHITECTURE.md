# System Architecture (HLD & LLD)

## 1. High-Level Architecture

The platform is structured as a **modular monolith** (FastAPI backend + in-process/swappable async ingestion worker) paired with a **Next.js App Router frontend**. Clean module boundaries isolate ingestion, parsing, chunking, contextualization, embeddings, indexing, retrieval, reranking, generation, citations, evaluation, security, knowledge graph, structured SQL retrieval, and monitoring—allowing horizontal worker extraction only when workload metrics justify microservices.

```mermaid
flowchart TD
    UI["Next.js Frontend (App Router + TanStack Query)"]
    API["FastAPI REST + SSE Gateway (/api/v1)"]
    AUTH["Auth, RBAC, Tenant & Policy Engine"]
    CACHE["Permission & Version-Aware Cache (Memory / Redis)"]

    subgraph Ingestion["Asynchronous Ingestion Pipeline"]
        UPL["Upload & Validation (MIME, Size, Zip-Bomb, Hash)"]
        PRS["Parser Registry (PDF, DOCX, PPTX, XLSX, CSV, HTML, MD, JSON, XML, TXT)"]
        CHK["Chunking Engine (12 Strategies + Deterministic SHA-256 ID)"]
        CTX["Contextual Enrichment Engine (Prompt-Versioned + Grounding Check)"]
        EMB["Embedding Provider (Local Hashed / BGE-M3 / Voyage / Jina / OpenAI)"]
        IDX["Atomic Index Activation (Vector Index + Contextual/Standard BM25 + KG)"]
    end

    subgraph Query["Authorization-Scoped Retrieval & Generation Pipeline"]
        QP["Query Processor (Normalize, NER, Intent, Rewrite, Injection Check)"]
        HR["Parallel Hybrid Retrieval (Dense + Contextual BM25, Auth-Filtered)"]
        RRF["Weighted Reciprocal Rank Fusion (k=60)"]
        RRK["Reranker + MMR Diversity (Timeout Fallback)"]
        ASM["Context Assembler (Token Budget, Dedup, Conflict Check)"]
        GEN["Grounded LLM Generator (Structured JSON + SSE Streaming)"]
        CIT["Citation Validator (Auth, Version & Excerpt Verification)"]
    end

    subgraph Storage["Persistence Layer"]
        DB[("SQLite (local) / PostgreSQL 16 + pgvector + RLS")]
        OBJ[("Object Storage (Local FS / S3-MinIO)")]
        OBS["Prometheus /metrics + Structured JSON Logs + OTel Hook"]
    end

    UI -->|HTTPS / JWT / SSE| API
    API --> AUTH
    AUTH --> CACHE
    API --> UPL
    UPL --> OBJ
    UPL --> PRS --> CHK --> CTX --> EMB --> IDX --> DB
    AUTH --> QP --> HR --> RRF --> RRK --> ASM --> GEN --> CIT --> UI
    HR --> DB
    HR --> CACHE
    CIT --> DB
    API --> OBS
```

## 2. Database Entity-Relationship Diagram (ERD)

```mermaid
erDiagram
    ORGANIZATIONS ||--o{ TENANTS : has
    TENANTS ||--o{ USERS : contains
    TENANTS ||--o{ DOCUMENTS : owns
    ROLES ||--o{ USERS : assigns
    ROLES ||--o{ ROLE_PERMISSIONS : grants
    PERMISSIONS ||--o{ ROLE_PERMISSIONS : includes

    DOCUMENTS ||--o{ DOCUMENT_VERSIONS : versions
    DOCUMENTS ||--o{ DOCUMENT_PERMISSIONS : restricts
    DOCUMENT_VERSIONS ||--o{ DOCUMENT_SECTIONS : outlines
    DOCUMENT_VERSIONS ||--o{ DOCUMENT_CHUNKS : splits_into
    DOCUMENT_CHUNKS ||--o| CONTEXTUAL_METADATA : enriched_by
    DOCUMENT_CHUNKS ||--o{ EMBEDDINGS : vectorized_as
    INDEX_VERSIONS ||--o{ EMBEDDINGS : scopes

    DOCUMENT_VERSIONS ||--o{ INGESTION_JOBS : processed_by
    INGESTION_JOBS ||--o{ INGESTION_FAILURES : logs

    USERS ||--o{ CONVERSATIONS : starts
    CONVERSATIONS ||--o{ MESSAGES : contains
    MESSAGES ||--o{ CITATIONS : references
    MESSAGES ||--o{ FEEDBACK : rated_by

    RETRIEVAL_RUNS ||--o{ RETRIEVAL_CANDIDATES : returns
    EVALUATION_DATASETS ||--o{ EVALUATION_RUNS : benchmarks
    TENANTS ||--o{ AUDIT_LOGS : records
    TENANTS ||--o{ KG_ENTITIES : scopes
    KG_ENTITIES ||--o{ KG_RELATIONS : connects
```

## 3. Data Flow Diagram (Ingestion State Machine)

```mermaid
stateDiagram-v2
    [*] --> UPLOADED
    UPLOADED --> VALIDATING
    VALIDATING --> PARSING
    VALIDATING --> FAILED
    PARSING --> CHUNKING
    PARSING --> FAILED
    CHUNKING --> CONTEXTUALIZING
    CHUNKING --> FAILED
    CONTEXTUALIZING --> EMBEDDING
    CONTEXTUALIZING --> FAILED
    EMBEDDING --> INDEXING
    EMBEDDING --> FAILED
    INDEXING --> READY: Atomic Revision Swap
    INDEXING --> FAILED
    UPLOADED --> CANCELLED
    VALIDATING --> CANCELLED
    PARSING --> CANCELLED
    CHUNKING --> CANCELLED
    CONTEXTUALIZING --> CANCELLED
    EMBEDDING --> CANCELLED
    INDEXING --> CANCELLED
    FAILED --> VALIDATING: Safe Retry
```

> **Invariant:** Only `document_versions` with `is_active = True` AND `status = READY` are eligible for retrieval. Re-indexing builds a new version or staging index and swaps atomically after all stages pass.

## 4. Query & Citation Verification Sequence Diagram

```mermaid
sequenceDiagram
    actor User
    participant UI as Next.js Frontend
    participant API as FastAPI /query/stream
    participant Auth as Auth & Policy
    participant QP as Query Processor
    participant Ret as Hybrid Retrieval + RRF
    participant Rrk as Reranker + MMR
    participant Gen as Grounded Generator
    participant Cit as Citation Validator

    User->>UI: Submit question
    UI->>API: POST /api/v1/query/stream (Bearer JWT)
    API->>Auth: Verify token, resolve tenant_id & role
    Auth->>Auth: Compute authorized doc_id set
    API->>QP: Normalize, NER, classify intent, check injection
    API->>Ret: Parallel Dense + Contextual BM25 (auth-scoped IDs only)
    Ret->>Ret: Weighted RRF fusion (k=60)
    Ret->>Rrk: Top-N candidates -> rerank + MMR (fallback on timeout)
    Rrk->>Gen: Original source passages + conflict check
    Gen-->>UI: SSE status/token stream
    Gen->>Cit: Structured answer + candidate citation IDs
    Cit->>Cit: Verify source_id, doc_id, version & excerpt
    Cit-->>UI: SSE final event (verified answer, citations, evidence_status)
```

## 5. Deployment Architecture

```mermaid
flowchart LR
    subgraph Client
        Browser["Web Browser"]
    end
    subgraph Edge
        Proxy["Reverse Proxy / TLS (Optional Nginx/Traefik)"]
    end
    subgraph App["Application Tier (Docker Compose)"]
        FE["frontend:3000 (Next.js)"]
        BE["backend:8000 (FastAPI + Worker)"]
    end
    subgraph Data["Data Tier"]
        PG["postgres:5432 (PostgreSQL 16 + pgvector)"]
        RD["redis:6379 (Cache / Queue)"]
        MO["minio:9000 (S3 Object Storage)"]
        OS["opensearch:9200 (Optional Profile)"]
    end
    subgraph Obs["Monitoring Profile"]
        PM["prometheus:9090"]
        GF["grafana:3001"]
    end
    Browser --> Proxy
    Proxy --> FE
    Proxy --> BE
    BE --> PG
    BE --> RD
    BE --> MO
    BE -.-> OS
    PM -->|scrape /metrics| BE
    GF --> PM
```

## 6. Low-Level Module Boundaries (`backend/app/`)
- `config/`: Pydantic `Settings` class, environment validation, provider/feature flag configuration.
- `core/`: Correlation-ID contextvar, structured JSON logging with redaction, cache abstraction (`MemoryCache` / `RedisCache`), deterministic hashing (`create_chunk_id`, `content_hash`), domain exceptions.
- `models/`: Normalized SQLAlchemy 2.0 ORM entities (28+ tables including KG and industrial alarm/asset tables).
- `schemas/`: Strict Pydantic v2 contracts for API inputs/outputs.
- `security/`: Password hashing, JWT tokens, RBAC + document-level authorization policy engine, upload validation (MIME/magic/zip-bomb), PII redactor, prompt-injection detector, audit trail helper.
- `storage/`: `ObjectStorage` Protocol + `LocalFileStorage` + `S3ObjectStorage` adapter.
- `parsing/`: Unified parser registry (TXT, MD, HTML, JSON, XML, CSV, XLSX, PDF, DOCX, PPTX, image OCR hook) with provenance preservation.
- `chunking/`: 12 configurable strategies + validation + `create_chunk_id`.
- `contextualization/`: Prompt-versioned contextual enrichment engine, JSON validator, grounding verifier, batch/cache wrapper, provider interface + grounded extractive local fallback.
- `embeddings/`: `EmbeddingProvider` & `ContextualEmbeddingProvider` protocols; local deterministic hashed n-gram provider + adapters for `sentence_transformers` (BGE-M3), `voyage`, `jina`, and `openai_compatible`.
- `indexing/`: Exact/ANN vector index (`InMemoryVectorIndex` backed by DB vectors + `PgVectorAdapter` SQL for PostgreSQL) and `BM25Index` (Contextual & Standard) with exact-identifier tokenizer + `OpenSearchAdapter`.
- `query_processing/`: Query normalization, NER, 8-way intent classifier, intent-preserving rewrite/expansion, multi-query decomposition, follow-up reformulation.
- `retrieval/`: Authorization-scoped parallel Dense + BM25 execution, `reciprocal_rank_fusion`, score provenance.
- `reranking/`: `RerankerProvider` protocol, `LocalCrossScorerReranker`, optional BGE/Cohere/Voyage adapters, MMR diversity, timeout fallback.
- `generation/`: Context assembler, conflict detector, provider-independent LLM interface (`local_grounded`, `openai_compatible`, `anthropic`, `ollama`), SSE streaming helper.
- `citations/`: Strict verification of every citation against authorized retrieval outputs.
- `knowledge_graph/`: Tenant-isolated entity/relation extractor, adjacency list, BFS/DFS multi-hop traversal, optional Neo4j adapter.
- `structured_retrieval/`: Allowlisted read-only SQL analytics engine for industrial alarms, assets, and maintenance KPIs.
- `evaluation/`: Dataset loader, retrieval/generation/system metrics, bootstrap CIs, ablation runner (A–G), report exporter.
- `workers/`: Async ingestion state-machine runner, retry/backoff, DLQ recording, cancellation, atomic activation.
- `monitoring/`: Prometheus counters/histograms/gauges, readiness checks, model/prompt/index registry helpers.
- `api/`: Versioned FastAPI routers under `/api/v1` plus `/health/live`, `/health/ready`, `/metrics`.

## 7. Data Structures & Complexity Notes
| Structure / Algorithm | Usage | Time Complexity | Space Complexity |
| :--- | :--- | :--- | :--- |
| Hash Map (`dict`) | Metadata lookup, tenant scoping, chunk dedup, cache | O(1) avg | O(n) |
| Set (`set`) | Authorized doc ID filtering, RRF dedup | O(1) avg | O(n) |
| Inverted Index (`dict[term, dict[chunk_id, tf]]`) | Standard & Contextual BM25 retrieval | O(sum posting lists for query terms) | O(total tokens) |
| Weighted RRF + Sort | Merging dense + BM25 candidate rankings | O(m log m), m = unique candidates | O(m) |
| Matrix Dot Product (`numpy`) | Exact cosine similarity (normalized vectors) | O(N · d) local; O(log N) w/ pgvector HNSW | O(N · d) |
| MMR Greedy Selection | Diverse top-K reranking | O(K · N_cand) | O(N_cand) |
| Adjacency List + BFS/DFS | Tenant-scoped Knowledge Graph multi-hop | O(V + E) bounded by max depth | O(V + E) |
| LRU/TTL Cache (`OrderedDict`) | Query/embedding/retrieval caching | O(1) get/set/evict | O(capacity) |
