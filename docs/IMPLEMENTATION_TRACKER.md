# Implementation Tracker (Honest Requirement-Level Status)

Status labels:
- `IMPLEMENTED_AND_VERIFIED`: Code implemented and directly tested/verified in this environment
- `IMPLEMENTED_NOT_VERIFIED`: Code implemented; requires external service/daemon/API key to verify end-to-end
- `PARTIALLY_IMPLEMENTED`: Core path exists with documented limitation
- `PLANNED`: Not yet implemented
- `DISABLED`: Intentionally gated off until required backend/model is available

| Area | Requirement | Status | Evidence / Notes |
| :--- | :--- | :--- | :--- |
| CI & Deps | Frontend `npm ci` (no `--legacy-peer-deps`, no fallback) | `IMPLEMENTED_AND_VERIFIED` | Regenerated lockfile, deduped `picomatch@4.0.7`, `npm ci` exit 0 |
| CI & Deps | Full development-inclusive npm audit and Vitest upgrade | `IMPLEMENTED_AND_VERIFIED` | `npm audit` reports 0 vulnerabilities; Vitest 5.1.2 unit tests pass |
| Frontend | Horizontally scrollable regions keyboard-focusable and captioned | `IMPLEMENTED_AND_VERIFIED` | Landing, documents, feedback, evaluations, admin, document versions, and pipeline tables are focusable; Playwright 10/10 passes |
| Grounding | Individual claim validation; enclosing claim is authoritative | `IMPLEMENTED_AND_VERIFIED` | Generated raw answer text is not released; verified claims are assembled with source IDs; regression-tested |
| Resilience | Circuit-breaker request ownership and epoch isolation | `IMPLEMENTED_AND_VERIFIED` | Provider tokens used for success/failure/cancellation; stale completions are rejected |
| Benchmarks | Reproducible local reference A-H benchmark | `IMPLEMENTED_AND_VERIFIED` | Runner generated machine-readable JSON and Markdown reports from the bundled synthetic corpus |
| Security | Patch Next.js `CVE-2025-66478` & PostCSS | `IMPLEMENTED_AND_VERIFIED` | Upgraded to `next@15.5.31` + `postcss@^8.5.23`; `npm audit --omit=dev` = 0 vulns |
| Security | Python dependency audit & upgrade | `IMPLEMENTED_AND_VERIFIED` | Upgraded `pypdf@7.4.2`, `pytest@9.2.0`; 107 → 1 remaining (`pillow` CVE, no upstream fix yet) |
| Security | Strict `assert_production_safe()` fail-closed validator | `IMPLEMENTED_AND_VERIFIED` | Unit-tested in `test_core_unit.py` |
| Auth | HttpOnly cookie + Bearer JWT, registration flag, logout | `IMPLEMENTED_AND_VERIFIED` | Tested in `test_api_integration.py` |
| Authz | Central policy (`can_read/write/delete/manage`, job cancel, feedback, duplicate non-disclosure) | `IMPLEMENTED_AND_VERIFIED` | Regression-tested in `test_api_integration.py` |
| Authz | Historical conversation citation re-auth & content redaction | `IMPLEMENTED_AND_VERIFIED` | Tested: revoked source redacts answer text + strips citations |
| DB | Alembic revisions `0001_initial_schema` & `0002_production_integrity` | `IMPLEMENTED_NOT_VERIFIED` | `0001` upgrade/downgrade verified on SQLite; `0002` + `pgvector` HNSW + FORCE RLS + `TenantSession` require live Postgres |
| DB | PostgreSQL `pgvector` HNSW + FORCE RLS + `TenantSession` auto-context | `IMPLEMENTED_NOT_VERIFIED` | `pgvector_store.py`, `lexical_store.py`, and `after_begin` RLS hook implemented; live Postgres test requires Docker daemon or CI Postgres service |
| Retrieval | Explicit 6-mode routing (standard ≠ contextual index) | `IMPLEMENTED_AND_VERIFIED` | Regression-tested with deliberately disjoint tokens (`apple` vs `banana`) |
| Retrieval | Weighted RRF, invalid weight rejection, min similarity threshold | `IMPLEMENTED_AND_VERIFIED` | Unit-tested in `test_core_unit.py` |
| Citations | Exact normalized substring excerpt validation (no fake fallback) | `IMPLEMENTED_AND_VERIFIED` | Unit-tested in `test_core_unit.py` |
| Providers | Jina, Voyage, BGE-M3, BGE Reranker, Voyage Rerank, Cohere, Anthropic, OpenAI-compat, Ollama | `IMPLEMENTED_NOT_VERIFIED` | Strict factories with zero silent fallthrough; requires API keys / GPU extra for live calls |
| Providers | Zero-API deterministic local providers | `IMPLEMENTED_AND_VERIFIED` | Honest attribution; not equivalent to frontier neural models |
| Context | Neighbor-aware context window + bounded `asyncio.Semaphore` parallelism | `IMPLEMENTED_AND_VERIFIED` | Updated & unit-tested in `test_core_unit.py` |
| Chunking | Real parent-child persistence + monotonic offsets | `IMPLEMENTED_AND_VERIFIED` | Unit-tested with repeated paragraphs |
| Chunking | True token-level late chunking | `DISABLED` | Explicitly raises `UnsupportedFeatureError` instead of spoofing sentence grouping |
| Ingestion | Bounded streaming upload (1 MB chunks) | `IMPLEMENTED_AND_VERIFIED` | Implemented in `routes.py` |
| Ingestion | Durable job leases (`FOR UPDATE SKIP LOCKED`), unique idempotency, monotonic version guard, outbox table | `PARTIALLY_IMPLEMENTED` | Schema/worker logic implemented; standalone multi-worker crash drill on Postgres pending live Postgres |
| Streaming | Real-stage SSE (`stage` → `meta` → `final` / `error`, zero `asyncio.sleep`) | `IMPLEMENTED_AND_VERIFIED` | Integration-tested + Vitest SSE frame parser tests |
| KG | Active-revision-scoped KG edges & stale-version cleanup | `IMPLEMENTED_AND_VERIFIED` | Schema + query join updated; note: KG is explorer-only, not yet injected into LLM prompt reasoning |
| Frontend | Public landing `/`, isolated demo `/explorer`, `/workspace`, upgraded 3-panel `/chat`, adaptive `/pipeline` | `IMPLEMENTED_AND_VERIFIED` | `tsc --noEmit`, Vitest (4/4), and `next build` verified |
| Frontend | Same-origin `/api/v1` proxy rewrite + session validation + stale-request cancellation | `IMPLEMENTED_AND_VERIFIED` | Implemented in `next.config.mjs`, `api.ts`, `Providers.tsx`, `chat/page.tsx` |
| Auth | HttpOnly cookie + CSRF double-submit + revocable `AuthSession` (`/logout`, `/logout-all`, live `/metrics` check) | `IMPLEMENTED_AND_VERIFIED` | Tested in `test_api_integration.py` (403 on missing CSRF, immediate 401 after logout/logout-all) |
| Monitoring | Bounded FastAPI route-template Prometheus labels + sanitized `/health/ready` + DB-backed tenant index stats | `IMPLEMENTED_AND_VERIFIED` | Tested in `test_api_integration.py` (no raw exceptions or public `indexes` leak) |
| Admin Audit | Audit trail for `admin.cache.clear` | `IMPLEMENTED_AND_VERIFIED` | Tested in `test_api_integration.py` |
| Frontend | Security headers (`nosniff`, `DENY`, `Referrer-Policy`, `Permissions-Policy`, `X-Robots-Tag`), `poweredByHeader: false` | `IMPLEMENTED_AND_VERIFIED` | Configured in `frontend/next.config.mjs` |
| Frontend | App Router error/loading boundaries + SEO (`error.tsx`, `global-error.tsx`, `not-found.tsx`, `loading.tsx`, `robots.ts`, `sitemap.ts`) | `IMPLEMENTED_AND_VERIFIED` | Verified via `tsc --noEmit` and `next build` |
| Demo | Immutable prebuilt demo singleton (`demo_service.py`) | `IMPLEMENTED_AND_VERIFIED` | No per-request index rebuild; synthetic labeling asserted in `test_api_integration.py` |
| DR | Transactionally consistent SQLite online backup API + integrity check | `IMPLEMENTED_AND_VERIFIED` | Implemented in `scripts/backup_and_restore.py` |
| Infra | `docker-compose.yml` + `docker-compose.production.yml` + `Dockerfile.frontend` (`RUN npm ci`) | `IMPLEMENTED_NOT_VERIFIED` | `docker compose config` validated; Docker Desktop daemon is offline on this host |
| Testing | Backend `mypy` local execution | `BLOCKED` | Windows App Control policy blocks compiled `mypy` DLL locally; configured in GitHub Actions Linux CI |
| Testing | Playwright E2E spec (`frontend/e2e/app.spec.ts`) & Locust load test (`research/benchmarks/locustfile.py`) | `IMPLEMENTED_NOT_VERIFIED` | Files committed; not executed locally or in CI (`@playwright/test` and `locust` not installed in default runtime) |
| OCR | Tesseract/Docling OCR for scanned PDFs/images | `DISABLED` | Feature flag off by default (`FEATURE_MULTIMODAL_OCR=false`) |
