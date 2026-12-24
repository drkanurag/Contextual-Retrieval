"""Fenced queues, durable lexical search, revocable sessions and versioned vectors.

Revision ID: 0002_production_integrity
Revises: 0001_initial_schema
"""
from alembic import op
from sqlalchemy import Column, DateTime, String, inspect, text

revision = "0002_production_integrity"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    from app.models.entities import AuthSession, LexicalChunk, LexicalTerm

    # 0001 imports live metadata; inspect to support both existing and fresh databases.
    additions = {
        "ingestion_jobs": [Column("ownership_token", String(36))],
        "outbox_events": [Column("ownership_token", String(36)), Column("lease_expires_at", DateTime(timezone=True))],
        "document_versions": [Column("index_generation", String(64), nullable=False, server_default="v1")],
        "embeddings": [Column("provider", String(64), nullable=False, server_default="local_hashed"),
                       Column("index_generation", String(64), nullable=False, server_default="v1")],
    }
    for table, columns in additions.items():
        existing = {c["name"] for c in inspect(bind).get_columns(table)}
        for column in columns:
            if column.name not in existing:
                op.add_column(table, column)
    for model in (AuthSession, LexicalChunk, LexicalTerm):
        model.__table__.create(bind, checkfirst=True)
    constraints = {c["name"] for c in inspect(bind).get_unique_constraints("embeddings")}
    if "uq_chunk_model_variant" in constraints:
        with op.batch_alter_table("embeddings") as batch:
            batch.drop_constraint("uq_chunk_model_variant", type_="unique")
            batch.create_unique_constraint("uq_embedding_identity", ["chunk_id", "provider", "model_version", "variant", "index_generation"])
    if bind.dialect.name != "postgresql":
        return
    bind.execute(text("DROP INDEX IF EXISTS ix_embeddings_hnsw_cosine"))
    bind.execute(text("ALTER TABLE embeddings ALTER COLUMN embedding_vec TYPE vector USING embedding_vec::vector"))
    # Backfill retains every recorded dimension; malformed old JSON fails migration visibly.
    bind.execute(text("UPDATE embeddings SET embedding_vec=vector_json::text::vector WHERE embedding_vec IS NULL"))
    bind.execute(text("ALTER TABLE embeddings ADD CONSTRAINT ck_vector_dimension CHECK (embedding_vec IS NULL OR vector_dims(embedding_vec)=dimension)"))
    from app.config.settings import get_settings

    for dimension in sorted({384, get_settings().embedding_dimension}):
        kind = "vector" if dimension <= 2000 else "halfvec"
        bind.execute(text(f"CREATE INDEX IF NOT EXISTS ix_embeddings_hnsw_{dimension} ON embeddings USING hnsw ((embedding_vec::{kind}({dimension})) {kind}_cosine_ops) WHERE dimension={dimension}"))
    for table in ("auth_sessions", "lexical_chunks", "lexical_terms"):
        bind.execute(text(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
        bind.execute(text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
        bind.execute(text(f"CREATE POLICY tenant_isolation ON {table} USING (tenant_id = NULLIF(current_setting('app.current_tenant_id',true),'')) WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id',true),''))"))

    # Bootstrap creates this NOLOGIN, NOBYPASSRLS role. It sees queue rows only;
    # runtime users cannot SET ROLE to it or execute arbitrary definer SQL.
    for table in ("ingestion_jobs", "outbox_events"):
        bind.execute(text(f"GRANT SELECT, UPDATE ON {table} TO ctx_dispatch"))
        bind.execute(text(f"CREATE POLICY queue_dispatch ON {table} TO ctx_dispatch USING (true) WITH CHECK (true)"))
    bind.execute(text("""
      CREATE FUNCTION public.claim_ingestion(p_worker text, p_token text, p_seconds integer)
      RETURNS TABLE(id varchar, tenant_id varchar) LANGUAGE plpgsql SECURITY DEFINER
      SET search_path=pg_catalog,public AS $$
      BEGIN
        IF p_seconds < 6 OR p_seconds > 3600 OR length(p_token) <> 36 THEN
          RAISE EXCEPTION 'Invalid lease';
        END IF;
        UPDATE public.ingestion_jobs j SET status=CASE WHEN cancel_requested THEN 'CANCELLED' ELSE 'DEAD_LETTER' END,
          lease_expires_at=NULL, ownership_token=NULL, completed_at=clock_timestamp()
        WHERE j.status NOT IN ('READY','CANCELLED','DEAD_LETTER')
          AND (j.lease_expires_at IS NULL OR j.lease_expires_at < clock_timestamp())
          AND (j.cancel_requested OR j.attempts >= j.max_attempts);
        RETURN QUERY WITH candidate AS (
          SELECT j.id FROM public.ingestion_jobs j
          WHERE NOT j.cancel_requested AND j.attempts < j.max_attempts AND j.available_at <= clock_timestamp()
            AND (j.status IN ('UPLOADED','FAILED') OR
              (j.status IN ('VALIDATING','PARSING','CHUNKING','CONTEXTUALIZING','EMBEDDING','INDEXING')
               AND j.lease_expires_at < clock_timestamp()))
          ORDER BY j.created_at LIMIT 1 FOR UPDATE SKIP LOCKED
        ) UPDATE public.ingestion_jobs j SET status='VALIDATING', worker_id=p_worker,
          ownership_token=p_token, lease_expires_at=clock_timestamp()+make_interval(secs=>p_seconds),
          started_at=clock_timestamp(), attempts=j.attempts+1, completed_at=NULL
          FROM candidate c WHERE j.id=c.id RETURNING j.id,j.tenant_id;
      END $$
    """))
    bind.execute(text("""
      CREATE FUNCTION public.claim_outbox(p_token text)
      RETURNS TABLE(id varchar, tenant_id varchar) LANGUAGE sql SECURITY DEFINER
      SET search_path=pg_catalog,public AS $$
        WITH candidate AS (
          SELECT e.id FROM public.outbox_events e WHERE NOT e.processed
            AND (e.lease_expires_at IS NULL OR e.lease_expires_at < clock_timestamp())
          ORDER BY e.created_at LIMIT 1 FOR UPDATE SKIP LOCKED
        ) UPDATE public.outbox_events e SET ownership_token=p_token,
          lease_expires_at=clock_timestamp()+interval '90 seconds'
          FROM candidate c WHERE e.id=c.id RETURNING e.id,e.tenant_id
      $$
    """))
    for function in ("claim_ingestion(text,text,integer)", "claim_outbox(text)"):
        bind.execute(text(f"ALTER FUNCTION public.{function} OWNER TO ctx_dispatch"))
        bind.execute(text(f"REVOKE ALL ON FUNCTION public.{function} FROM PUBLIC"))
        bind.execute(text(f"GRANT EXECUTE ON FUNCTION public.{function} TO ctx_worker"))
    bind.execute(text("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ctx_app, ctx_worker"))
    bind.execute(text("REVOKE ALL ON alembic_version FROM ctx_app, ctx_worker"))
    # Application roles must not change global role definitions.
    bind.execute(text("REVOKE INSERT, UPDATE, DELETE ON roles, permissions, role_permissions, organizations FROM ctx_app, ctx_worker"))


def downgrade() -> None:
    # A destructive down-migration would discard sessions, generation identities and
    # queue fencing. Roll back the application with compatible schema, never these data.
    if op.get_bind().dialect.name == "postgresql":
        raise RuntimeError("Use an application rollback or restore a tested backup; production integrity schema is retained.")
