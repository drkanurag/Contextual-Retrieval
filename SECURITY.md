# Security Policy

## Reporting a Vulnerability
Do **not** open a public issue for security vulnerabilities. Contact the repository maintainers privately with reproduction steps, affected component, and potential impact.

## Implemented Controls
- **Authentication:** Salted PBKDF2-HMAC-SHA256 (260,000 iterations) password hashing + HS256 JWT tokens with expiration.
- **Pre-Retrieval Authorization:** Tenant isolation, RBAC (`admin`, `editor`, `analyst`, `viewer`), and document visibility/ACL checks execute *before* vector/BM25 retrieval, KG traversal, or cache lookups.
- **Database Hardening:** Parameterized SQLAlchemy queries; PostgreSQL 16 Row-Level Security policies provided in `backend/migrations/postgresql_rls.sql`.
- **Upload Safety:** Extension allowlist, size limits, filename sanitization, and OOXML zip-bomb defense (entry count, uncompressed size, compression ratio, traversal checks).
- **AI Security:** Untrusted-data framing for contextualization and generation, indirect prompt-injection heuristic detection & flagging, strict citation verification, and allowlisted read-only SQL templates.
- **HTTP Hardening:** `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy`, correlation IDs, and per-route sliding-window rate limiting.
- **Production Guard:** Refuses startup when `APP_ENV=production` with default/weak `SECRET_KEY`.

## Known Security Items / Action Required Before Public Deployment
1. **Next.js Advisory:** `npm install` reported `CVE-2025-66478` against `next@15.1.3` and audit findings across transitive frontend dependencies. Upgrade Next.js to the latest patched 15.x release and re-run `npm audit` before public deployment.
2. **Default Demo Credentials:** Set `ENABLE_DEMO_SEED=false` and rotate all secrets (`SECRET_KEY`, DB/MinIO/Grafana passwords) in staging/production.
3. **TLS Termination:** Deploy behind a TLS-terminating reverse proxy in production; never expose plain HTTP APIs publicly.
4. **Metrics Endpoint:** `/metrics` requires an `admin` bearer JWT token.
