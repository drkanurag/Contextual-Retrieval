"""Native PostgreSQL pgvector cosine-distance retrieval & persistence adapter.

Executed directly when `settings.is_postgres` is True; uses dimension-specific
`vector(N)` / `halfvec(N)` expressions matching the partial HNSW indexes created
in `0002_production_integrity.py`, enforces complete embedding identity on writes,
and enforces tenant_id, active document revision, and authorized_doc_ids in SQL
before returning any candidate rows.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.indexing.vector_index import VectorHit

SUPPORTED_EMBEDDING_DIMENSIONS: frozenset[int] = frozenset(
    {64, 128, 256, 384, 512, 768, 1024, 1536, 2048, 3072, 4096}
)


def resolve_pgvector_expression(dimension: int, *, column: str = "e.embedding_vec") -> tuple[str, str]:
    """Return validated `(indexed_expr, cast_type)` matching partial HNSW expression indexes.

    Only validated integer dimensions from `SUPPORTED_EMBEDDING_DIMENSIONS` and
    fixed literals (`vector` or `halfvec`) are ever interpolated into SQL.
    """
    dim = int(dimension)
    if dim not in SUPPORTED_EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"Unsupported embedding dimension {dim}. "
            f"Supported dimensions: {sorted(SUPPORTED_EMBEDDING_DIMENSIONS)}"
        )
    if column not in {"e.embedding_vec", "embedding_vec"}:
        raise ValueError("Invalid vector column identifier.")
    vector_type = "vector" if dim <= 2000 else "halfvec"
    cast_type = f"{vector_type}({dim})"
    return f"{column}::{cast_type}", cast_type


def format_pgvector(vector: list[float]) -> str:
    """Serialize a float vector into PostgreSQL pgvector literal format."""
    return "[" + ",".join(f"{float(v):.6f}" for v in vector) + "]"


async def upsert_pgvector_embedding(
    db: AsyncSession,
    *,
    chunk_id: str,
    tenant_id: str,
    model_version: str,
    variant: str,
    vector: list[float],
    provider: str = "local_hashed",
    index_generation: str = "v1",
) -> None:
    """Persist native `vector` value for the exact immutable embedding identity."""
    if not vector:
        raise ValueError("Embedding vector cannot be empty.")
    dim = len(vector)
    if dim not in SUPPORTED_EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"Unsupported embedding dimension {dim}. "
            f"Supported dimensions: {sorted(SUPPORTED_EMBEDDING_DIMENSIONS)}"
        )
    vec_literal = format_pgvector(vector)
    await db.execute(
        text(
            """
            UPDATE embeddings
            SET embedding_vec = CAST(:vec AS vector),
                dimension = :dimension
            WHERE chunk_id = :chunk_id
              AND tenant_id = :tenant_id
              AND provider = :provider
              AND model_version = :model_version
              AND variant = :variant
              AND index_generation = :index_generation
            """
        ),
        {
            "vec": vec_literal,
            "chunk_id": chunk_id,
            "tenant_id": tenant_id,
            "provider": provider,
            "model_version": model_version,
            "variant": variant,
            "index_generation": index_generation,
            "dimension": dim,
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
    """Execute partial HNSW-indexed cosine-distance search with pre-retrieval ACLs."""
    if not authorized_doc_ids:
        return []
    if not query_vector:
        raise ValueError("Query vector cannot be empty.")
    dim = len(query_vector)
    indexed_expr, cast_type = resolve_pgvector_expression(dim)
    vec_literal = format_pgvector(query_vector)
    doc_ids = sorted(authorized_doc_ids)
    # Only validated int dimension and fixed literals ("vector"/"halfvec") are interpolated.
    stmt = text(
        f"""
        SELECT
            e.chunk_id,
            1.0 - ({indexed_expr} <=> CAST(:qvec AS {cast_type})) AS score
        FROM embeddings e
        INNER JOIN document_chunks c ON c.chunk_id = e.chunk_id
        INNER JOIN document_versions v ON v.id = c.document_version_id
        INNER JOIN documents d ON d.id = c.document_id
        WHERE e.tenant_id = :tenant_id
          AND e.dimension = :dimension
          AND e.provider = :provider
          AND e.model_version = :model_version
          AND e.index_generation = :index_generation
          AND e.variant = :variant
          AND e.embedding_vec IS NOT NULL
          AND v.index_generation = :index_generation
          AND v.is_active = true
          AND v.version_number = d.active_version
          AND d.is_deleted = false
          AND d.status = 'READY'
          AND c.document_id = ANY(:doc_ids)
        ORDER BY {indexed_expr} <=> CAST(:qvec AS {cast_type})
        LIMIT :top_k
        """
    )
    rows = (
        await db.execute(
            stmt,
            {
                "qvec": vec_literal,
                "tenant_id": tenant_id,
                "dimension": dim,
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
