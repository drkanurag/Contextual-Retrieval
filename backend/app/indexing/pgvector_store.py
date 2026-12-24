"""Native PostgreSQL pgvector cosine-distance retrieval & persistence adapter.

Executed directly when `settings.is_postgres` is True; enforces tenant_id,
active document revision, authorized_doc_ids, and model_version in SQL before
returning any candidate rows.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.indexing.vector_index import VectorHit


def format_pgvector(vector: list[float]) -> str:
    """Serialize a float vector into PostgreSQL pgvector literal format."""
    return "[" + ",".join(f"{float(v):.6f}" for v in vector) + "]"


async def upsert_pgvector_embedding(
    db: AsyncSession,
    *,
    chunk_id: str,
    model_version: str,
    variant: str,
    vector: list[float],
    provider: str = "local_hashed",
    index_generation: str = "v1",
) -> None:
    """Persist native `vector` column value on PostgreSQL deployments."""
    if not vector:
        raise ValueError("Embedding vector cannot be empty.")
    vec_literal = format_pgvector(vector)
    await db.execute(
        text(
            """
            UPDATE embeddings
            SET embedding_vec = CAST(:vec AS vector),
                provider = :provider,
                index_generation = :index_generation,
                dimension = :dimension
            WHERE chunk_id = :chunk_id
              AND model_version = :model_version
              AND variant = :variant
            """
        ),
        {
            "vec": vec_literal,
            "chunk_id": chunk_id,
            "model_version": model_version,
            "variant": variant,
            "provider": provider,
            "index_generation": index_generation,
            "dimension": len(vector),
        },
    )


async def search_pgvector(
    db: AsyncSession,
    *,
    query_vector: list[float],
    tenant_id: str,
    authorized_doc_ids: set[str],
    model_version: str,
    variant: str,
    top_k: int = 20,
    min_score: float = 0.01,
    provider: str = "local_hashed",
    index_generation: str = "v1",
) -> list[VectorHit]:
    """Execute HNSW-indexed cosine-distance search in PostgreSQL with pre-retrieval ACLs."""
    if not authorized_doc_ids:
        return []
    vec_literal = format_pgvector(query_vector)
    doc_ids = sorted(authorized_doc_ids)
    stmt = text(
        """
        SELECT
            e.chunk_id,
            1.0 - (e.embedding_vec <=> CAST(:qvec AS vector)) AS score
        FROM embeddings e
        INNER JOIN document_chunks c ON c.chunk_id = e.chunk_id
        INNER JOIN document_versions v ON v.id = c.document_version_id
        INNER JOIN documents d ON d.id = c.document_id
        WHERE e.tenant_id = :tenant_id
          AND e.model_version = :model_version
          AND e.provider = :provider
          AND e.index_generation = :index_generation
          AND e.variant = :variant
          AND e.embedding_vec IS NOT NULL
          AND d.is_deleted = false
          AND d.status = 'READY'
          AND v.is_active = true
          AND c.document_id = ANY(:doc_ids)
        ORDER BY e.embedding_vec <=> CAST(:qvec AS vector)
        LIMIT :top_k
        """
    )
    rows = (
        await db.execute(
            stmt,
            {
                "qvec": vec_literal,
                "tenant_id": tenant_id,
                "model_version": model_version,
                "provider": provider,
                "index_generation": index_generation,
                "variant": variant,
                "doc_ids": doc_ids,
                "top_k": int(top_k),
            },
        )
    ).all()
    hits: list[VectorHit] = []
    for chunk_id, score in rows:
        sc = float(score)
        if sc >= min_score:
            hits.append(VectorHit(chunk_id=str(chunk_id), score=round(sc, 6), rank=len(hits) + 1))
    return hits
