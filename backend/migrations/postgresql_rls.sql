-- PostgreSQL 16 + pgvector Row-Level Security (RLS) hardening script.
-- Execute as migration administrator after Alembic creates base tables.
-- Runtime application role MUST set `app.current_tenant_id` per transaction:
--   SET LOCAL app.current_tenant_id = '<tenant-uuid>';

CREATE EXTENSION IF NOT EXISTS vector;

DO $$
DECLARE
    tbl text;
    tenant_tables text[] := ARRAY[
        'documents',
        'document_versions',
        'document_permissions',
        'document_sections',
        'document_chunks',
        'contextual_metadata',
        'embeddings',
        'index_versions',
        'ingestion_jobs',
        'ingestion_failures',
        'retrieval_runs',
        'retrieval_candidates',
        'conversations',
        'messages',
        'citations',
        'feedback',
        'evaluation_datasets',
        'evaluation_runs',
        'audit_logs',
        'notification_events',
        'kg_entities',
        'kg_relations',
        'industrial_assets',
        'industrial_alarm_events',
        'maintenance_records'
    ];
BEGIN
    FOREACH tbl IN ARRAY tenant_tables LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I;', tbl);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I USING (tenant_id = current_setting(''app.current_tenant_id'', true)) WITH CHECK (tenant_id = current_setting(''app.current_tenant_id'', true));',
            tbl
        );
    END LOOP;
END $$;

-- Example pgvector HNSW index (when using native vector column in PostgreSQL deployments):
-- ALTER TABLE embeddings ADD COLUMN IF NOT EXISTS embedding_vec vector(384);
-- CREATE INDEX IF NOT EXISTS ix_embeddings_hnsw_cosine
--   ON embeddings USING hnsw (embedding_vec vector_cosine_ops)
--   WITH (m = 16, ef_construction = 64);
