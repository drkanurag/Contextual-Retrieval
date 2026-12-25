# Contextual Retrieval AI Platform

A modular, security-hardened, evidence-grounded **Contextual Retrieval-Augmented Generation (RAG)** platform engineered with FastAPI, SQLAlchemy 2.0 (async), and Next.js (App Router, TypeScript, Tailwind CSS).

Unlike conventional PDF chatbots that embed isolated chunks, this platform separates **indexing-time contextual enrichment** from **evidence-time original passages**, enforces **pre-retrieval tenant and document authorization**, combines **Contextual Embeddings + Contextual BM25** with **Weighted Reciprocal Rank Fusion (RRF)** and **reranking + MMR**, validates every returned **source citation**, flags **conflicting evidence**, abstains when **evidence is insufficient**, and ships a **reproducible A–H ablation benchmark harness**.

> **Honest Local Mode:** Out of the box, the platform runs locally with **zero paid API subscriptions** using deterministic local providers (`local_hashed`, `local_extractive`, `local_lexical_semantic_reranker`, `local_grounded`). Neural and cloud adapters (`sentence_transformers`/BGE-M3, Voyage Context, Cohere Rerank, OpenAI-compatible, Ollama) are opt-in via environment variables. Local deterministic providers are designed for reproducible CI, architecture validation, and structural/lexical retrieval—not as semantic equivalents to frontier neural models.

---

## Architecture

```text
Multi-Format Upload (PDF/DOCX/PPTX/XLSX/CSV/JSON/XML/HTML/MD/TXT)
  -> Validation (extension, size, zip-bomb defense, SHA-256)
  -> Parsing & Hierarchy Extraction (+ optional PII redaction)
  -> Chunking (12 strategies + deterministic SHA-256 chunk_id)
  -> Contextual Enrichment (strict JSON, grounding check, cached)
  -> Dual Indexing (Standard & Contextual BM25 + Vector Embeddings)
  -> Atomic Revision Activation (READY only after all stages pass)

Query -> Pre-Retrieval Auth (tenant + RBAC + document ACLs)
  -> Query Understanding (NER, 8-way intent, follow-up rewrite, injection check)
  -> Parallel Hybrid Retrieval (Dense + Contextual BM25)
  -> Weighted Reciprocal Rank Fusion (k=60)
  -> Reranking + MMR Diversity (timeout fallback to RRF)
  -> Context Assembly + Conflict Detection
  -> Grounded Generation (original_text only) + SSE Streaming
  -> Strict Citation Validator (existence, version, excerpt check)
```

Full diagrams (HLD, LLD, ERD, State Machine, Sequence, Deployment) live in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Repository Structure

```text
contextual-retrieval/
├── backend/
│   ├── app/
│   │   ├── api/                 # Versioned REST + SSE endpoints (/api/v1) & auth deps
│   │   ├── chunking/            # 12 chunking strategies + deterministic SHA-256 IDs
│   │   ├── citations/           # Strict citation validator
│   │   ├── config/              # Pydantic Settings & feature flags
│   │   ├── contextualization/   # Prompt-versioned contextual enrichment + grounding check
│   │   ├── core/                # DB engine, cache, structured JSON logging, hashing
│   │   ├── embeddings/          # Provider protocols + local/Voyage/BGE/OpenAI adapters
│   │   ├── evaluation/          # P@K, R@K, Hit@K, MRR, NDCG, MAP, bootstrap CI, A-H runner
│   │   ├── generation/          # Context assembly, conflict check, grounded synthesizer
│   │   ├── indexing/            # Standard/Contextual BM25 + cosine/dot/L2 vector index
│   │   ├── knowledge_graph/     # Feature-flagged tenant KG + BFS multi-hop traversal
│   │   ├── models/              # Normalized SQLAlchemy 2.0 ORM (28+ tables)
│   │   ├── monitoring/          # Prometheus metrics registry
│   │   ├── parsing/             # Multi-format parsers + quality reports
│   │   ├── reranking/           # Cross-scorer, Cohere adapter, MMR, timeout fallback
│   │   ├── retrieval/           # Query processor + parallel hybrid retrieval + RRF
│   │   ├── schemas/             # Pydantic v2 API contracts
│   │   ├── security/            # PBKDF2, HS256 JWT, RBAC/ACL, guards, PII, audit
│   │   ├── services/            # Retrieval orchestration & idempotent DB bootstrap
│   │   ├── storage/             # Local filesystem & S3/MinIO object storage
│   │   ├── structured_retrieval/# Allowlisted read-only SQL / industrial alarm analytics
│   │   └── workers/             # Async ingestion lifecycle worker with atomic swap
│   ├── migrations/              # Alembic env + PostgreSQL 16 pgvector RLS SQL
│   ├── tests/                   # Unit, integration, API, and security test suite
│   └── pyproject.toml
├── frontend/                    # Next.js App Router + React + TypeScript + Tailwind CSS
│   └── src/app/                 # 12 routes: login, dashboard, chat, search, documents,
│                                #   documents/[id], pipeline, knowledge-graph,
│                                #   evaluations, feedback, monitoring, admin
├── research/
│   ├── evaluation_datasets/     # Synthetic reference corpus & query sets
│   └── benchmarks/              # Reproducible benchmark JSON + Markdown report
├── infrastructure/
│   ├── docker/                  # Backend & frontend Dockerfiles
│   └── monitoring/              # Prometheus config
├── scripts/
│   ├── run_benchmarks.py        # Reproducible A–H ablation script
│   └── backup_and_restore.py    # SHA-256 verified backup & restore drill utility
├── docs/                        # PRD/BRD/SRS/TRD, Architecture, Threat Model, ADRs, Tracker
├── .github/workflows/ci.yml     # Lint, tests, benchmark, typecheck, build CI
├── docker-compose.yml           # Local/staging multi-service compose stack
└── .env.example
```

---

## Quick Start (Local Development — No Paid APIs Required)

### 1. Backend
```powershell
cd backend
uv venv .venv --python 3.13
uv pip install --python .venv\Scripts\python.exe -e ".[dev,parsers]"
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```
- API Docs: `http://localhost:8000/docs`
- Health Check: `http://localhost:8000/health/ready`
- Default local demo users (configured via `.env`, local dev only):
  - Admin: `admin` / `admin`
  - Analyst: `analyst@contextual.local` / `ChangeMe!User2026`

> Change all default credentials and `SECRET_KEY` before any non-local deployment.

### 2. Frontend
```powershell
cd frontend
npm ci
npm run dev
```
Open `http://localhost:3000`.

### 3. Docker Compose (Optional Full Stack)
```bash
docker compose up --build
# Optional Prometheus + Grafana profile:
docker compose --profile monitoring up --build
```

---

## Verification & Benchmark Commands

```powershell
# Backend unit, integration, and security tests
cd backend
.venv\Scripts\python.exe -m pytest -v
.venv\Scripts\ruff.exe check app tests

# Frontend typecheck, unit tests, and production build
cd frontend
npm run typecheck
npm test
npm run build

# Reproducible ablation benchmark (A–H)
backend\.venv\Scripts\python.exe scripts\run_benchmarks.py

# Backup & SHA-256-verified restore drill
backend\.venv\Scripts\python.exe scripts\backup_and_restore.py backup --source backend\data --dest backups\snap1
backend\.venv\Scripts\python.exe scripts\backup_and_restore.py restore --backup backups\snap1 --target tmp_restore
```

---

## Measured Reference Benchmark

See [`research/benchmarks/BENCHMARK_REPORT.md`](research/benchmarks/BENCHMARK_REPORT.md) for the exact timestamped run, dataset version, 95% bootstrap confidence intervals, latency percentiles, citation accuracy, abstention accuracy, and zero-API provider disclosures.

---

## Key Security & Production Notes
- **Pre-retrieval authorization:** Tenant & document permissions are checked *before* dense/BM25 retrieval, KG traversal, and caching.
- **Cache invalidation:** Tenant `permission_version` is embedded in every cache key and bumped on uploads, permission changes, reindexes, and deletes.
- **Dependency audit:** Production and development npm audits are currently clean after upgrading Vitest and retaining the pinned Next.js/PostCSS versions. Python advisories must be evaluated in each supported optional-dependency environment rather than from an unrelated global interpreter.
- **Industrial module:** Optional read-only allowlisted SQL analytics (`industrial_assets`, `industrial_alarm_events`, `maintenance_records`) provide exact counts/timelines rather than LLM-estimated KPIs. Human review is required for any diagnostic output.

---

## Documentation Index
- [`docs/PRD_BRD_SRS_TRD.md`](docs/PRD_BRD_SRS_TRD.md) — Product, business, software, and technical requirements, risk register, cost estimates
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — HLD, LLD, Mermaid diagrams, data structures & complexity
- [`docs/THREAT_MODEL_AND_SECURITY.md`](docs/THREAT_MODEL_AND_SECURITY.md) — STRIDE threat model, auth/RLS, AI security, DR plan
- [`docs/ADR.md`](docs/ADR.md) — Architecture Decision Records 001–007
- [`docs/IMPLEMENTATION_TRACKER.md`](docs/IMPLEMENTATION_TRACKER.md) — Phase-by-phase completion tracker
- [`SECURITY.md`](SECURITY.md) · [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`CHANGELOG.md`](CHANGELOG.md) · [`LICENSE`](LICENSE)
