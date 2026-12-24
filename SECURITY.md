# Security Policy & Audit Status

## Reporting a Vulnerability
Do **not** open a public issue for security vulnerabilities. Report privately to repository maintainers with reproduction steps and affected component.

## Security Audit Results (Verified v1.1.0)
- **Frontend (`npm audit --omit=dev`):** **0 vulnerabilities**. Upgraded `next` from `15.1.3` (`CVE-2025-66478`) to `15.5.31`, aligned `postcss` override to `^8.5.23`, and resolved `picomatch` cleanly to `4.0.7`. Clean `npm ci` works without `--legacy-peer-deps`.
- **Backend (`pip-audit --local`):** Reduced from **107 findings → 1 remaining** by upgrading `pypdf` (`5.9.0` → `7.4.2`), `pytest` (`8.4.2` → `9.2.0`), and `pytest-asyncio` (`0.26.0` → `1.5.0`).
  - *Remaining unpatched upstream advisory:* `pillow 13.0.0` (`CVE-2026-137940`, no fix version published at audit time, transitive via `python-pptx`). Note: image OCR/image parsing is disabled by default (`FEATURE_MULTIMODAL_OCR=false`).

## Implemented Security Controls
- **Strict Production Fail-Closed Validation:** `Settings.assert_production_safe()` rejects weak/default `SECRET_KEY`, `ENABLE_DEMO_SEED=true`, `APP_DEBUG=true`, `ENABLE_PUBLIC_REGISTRATION=true`, SQLite, `COOKIE_SECURE=false`, tenant-wide default document visibility, wildcard/loopback/HTTP CORS origins, default S3 credentials, and missing API keys for any selected cloud provider.
- **Centralized Pre-Retrieval Authorization:** Tenant isolation, RBAC, and document-level `read`/`write`/`admin` grants enforced via `app/security/authorization.py` across documents, ingestion jobs, cancellation, DLQ failures, conversations, historical citations, feedback, and active-revision KG edges.
- **Historical Revocation Redaction:** Loading a historical conversation re-checks every cited `document_id` against current permissions and active `READY` documents; if any source is revoked or deleted, the answer text and citations are redacted (`redacted: true`).
- **Duplicate Non-Disclosure:** Duplicate uploads return a generic HTTP 409 without disclosing another document's title or ID.
- **Bounded Uploads & Archive Guards:** Uploads stream in 1 MB chunks and abort before buffering oversized files; OOXML zip archives check entry count, traversal paths, uncompressed size, and compression ratio.
- **PostgreSQL RLS Ready:** `0001_initial_schema.py` creates tables before enabling & forcing RLS; `set_tenant_context()` applies transaction-local `set_config('app.current_tenant_id', ..., true)` safe for connection-pool reuse. *(Live PostgreSQL RLS integration test not yet executed locally because Docker Desktop daemon is offline.)*
- **Exact Citation Validation:** Verifies verbatim normalized substring presence—never substitutes unrelated text to mark an invalid citation verified.
- **Honest Metrics & Cookies:** Bounded FastAPI route-template Prometheus labels; HttpOnly cookie auth supported alongside Bearer JWT; `/metrics` requires dedicated `METRICS_SCRAPE_TOKEN` or admin JWT.
- **Local Dev Credentials Warning:** Default local dev credentials (`admin`/`admin`) are for local development only and must never be used in staging or production.
