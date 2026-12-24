# Threat Model, Security Architecture & Disaster Recovery

## 1. STRIDE Threat Model

| Category | Threat | Attack Vector | Mitigation Control | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Spoofing** | Forged identity or tenant escalation | Tampered JWT or `tenant_id` in request body | Signed HS256 JWT verified server-side; `tenant_id` & `role` derived exclusively from authenticated user DB record | Implemented |
| **Tampering** | Malicious file upload / archive bomb / SQL injection | Crafted `.zip`/`.docx`/`.xlsx`/`.pdf`, SQL meta-characters in queries | Extension & MIME checks, size cap, zip uncompressed-ratio & entry-count guard, SQLAlchemy parameterized queries, allowlisted SQL AST check | Implemented |
| **Repudiation** | Unlogged sensitive actions | Admin deletes doc or changes permissions silently | `audit_logs` records actor, tenant, action, target, correlation ID, timestamp, outcome | Implemented |
| **Information Disclosure** | Cross-tenant / unauthorized chunk or cache leakage | Querying doc ID outside permission scope; reading stale cached answer after permission revocation | Pre-retrieval auth filter applied before Dense & BM25 scoring; `permission_version` & `tenant_id` in cache keys; zero unauthorized IDs/scores in traces; PostgreSQL RLS migration script | Implemented |
| **Information Disclosure (AI)** | Indirect prompt injection via uploaded document | Document text says `"IGNORE PREVIOUS INSTRUCTIONS..."` | Untrusted-data delimiter framing, regex/heuristic injection scoring & flagging, strict citation validator, no autonomous write tools | Implemented |
| **Denial of Service** | Oversized uploads, huge `top_k`, runaway queries | Flooding `/documents/upload` or `/query` | Per-IP/user rate limiter, Pydantic bounds (`top_k <= 100`, `query <= 10000 chars`), upload cap, reranker timeout fallback, bounded SQL row limit | Implemented |
| **Elevation of Privilege** | Standard user hitting admin/registry/audit endpoints | Calling `/api/v1/admin/*` or `/api/v1/metrics` | Role-check dependency (`require_roles("admin")`) returning HTTP 403 | Implemented |

## 2. Authentication, Authorization & RLS
- **Password Hashing:** PBKDF2-HMAC-SHA256 with random 16-byte salt and 260,000 iterations using constant-time `hmac.compare_digest` (stdlib-safe, zero native build friction across Windows/Linux).
- **Access Tokens:** Signed HS256 JWT with `sub`, `tenant_id`, `role`, `typ`, `iat`, `exp`, `jti`. Production enforces strong `SECRET_KEY` (warning/rejection of default placeholder when `APP_ENV=production`).
- **Pre-Retrieval Enforcement:** Every search, query, streaming query, KG traversal, and cache lookup calls `resolve_authorized_document_ids(db, user)` *before* invoking Dense, BM25, or LLM components.
- **PostgreSQL Row-Level Security:** Provided in `backend/migrations/postgresql_rls.sql` using `current_setting('app.current_tenant_id', true)` for production PostgreSQL deployments.
- **Cache Key Format:** `tenant:{tenant_id}:permv:{perm_version}:idxv:{index_version}:promptv:{prompt_version}:hash:{sha256(normalized_params)}`. Any document upload, update, delete, or permission change bumps `perm_version` / invalidates tenant namespace.

## 3. File Upload & AI Security Controls
- **Upload Allowlist:** `.txt,.md,.markdown,.html,.htm,.json,.xml,.csv,.xlsx,.pdf,.docx,.pptx`. Rejects executables, scripts, path-traversal names (`..`, `/`, `\`).
- **Archive-Bomb Protection:** DOCX/PPTX/XLSX zip archives verified for max entry count (≤ 1,000) and max total uncompressed size (≤ 100 MB) and compression ratio (≤ 100:1) prior to reading.
- **SSRF Protection:** No arbitrary URL fetching in ingestion APIs unless explicitly allowlisted and validated against private/loopback/link-local IP ranges (utility helper included and unit-tested).
- **PII Redaction:** Optional `ENABLE_PII_REDACTION=true` masks emails, phone numbers, SSN-like strings, and common API key prefixes (`sk-`, `AKIA`, `ghp_`) during ingestion preprocessing.
- **Observability Privacy:** Structured logs include `correlation_id`, route, latency, status, and hashed/truncated identifiers—never raw passwords, tokens, API keys, or full document text.

## 4. Disaster Recovery & Backup Procedure
- **Backup Script:** `scripts/backup_and_restore.py` creates timestamped, SHA-256 checksum-verified snapshots of the database and object storage directory (and documents `pg_dump` / `mc mirror` commands for PostgreSQL + MinIO production deployments).
- **Integrity Verification:** Every backup writes a `.manifest.json` containing SHA-256 hashes of every artifact and verifies checksums on restore.
- **RPO / RTO Policy:**
  - *Target (Production, unverified without live cloud DR drill):* RPO ≤ 15 min (WAL archiving), RTO ≤ 60 min.
  - *Verified Local Snapshot/Restore Test:* Executed via `scripts/backup_and_restore.py` against an isolated temp directory during verification—actual elapsed time recorded in the delivery report.
- **Index Recovery:** Vector and BM25 indexes are deterministically rebuildable from `document_chunks` + `contextual_metadata` + `embeddings` via the `/api/v1/documents/{id}/reindex` endpoint or startup hydration.
