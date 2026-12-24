"""Initial full schema migration with optional PostgreSQL pgvector HNSW and RLS hardening.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    from app import models  # noqa: F401
    from app.core.database import Base

    if bind.dialect.name == "postgresql":
        bind.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))

    Base.metadata.create_all(bind=bind)

    if bind.dialect.name == "postgresql":
        # Add native pgvector column + HNSW cosine index for production vector retrieval
        bind.execute(text("ALTER TABLE embeddings ADD COLUMN IF NOT EXISTS embedding_vec vector(384);"))
        bind.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_embeddings_hnsw_cosine "
                "ON embeddings USING hnsw (embedding_vec vector_cosine_ops) "
                "WITH (m = 16, ef_construction = 64);"
            )
        )
        tenant_tables = [
            "documents",
            "document_versions",
            "document_permissions",
            "document_sections",
            "document_chunks",
            "contextual_metadata",
            "embeddings",
            "index_versions",
            "ingestion_jobs",
            "ingestion_failures",
            "outbox_events",
            "retrieval_runs",
            "retrieval_candidates",
            "conversations",
            "messages",
            "citations",
            "feedback",
            "evaluation_datasets",
            "evaluation_runs",
            "audit_logs",
            "notification_events",
            "kg_entities",
            "kg_relations",
            "industrial_assets",
            "industrial_alarm_events",
            "maintenance_records",
        ]
        for tbl in tenant_tables:
            bind.execute(text(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;"))
            bind.execute(text(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;"))
            bind.execute(text(f"DROP POLICY IF EXISTS tenant_isolation ON {tbl};"))
            bind.execute(
                text(
                    f"CREATE POLICY tenant_isolation ON {tbl} "
                    "USING (tenant_id::text = NULLIF(current_setting('app.current_tenant_id', true), '')) "
                    "WITH CHECK (tenant_id::text = NULLIF(current_setting('app.current_tenant_id', true), ''));"
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    from app import models  # noqa: F401
    from app.core.database import Base

    Base.metadata.drop_all(bind=bind)
