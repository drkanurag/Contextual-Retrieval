"""Durable BM25Okapi: tenant statistics, active revisions, no vector hydration."""

from collections import Counter

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.indexing.bm25 import BM25Hit, tokenize_bm25
from app.models.entities import DocumentChunk, DocumentVersion, LexicalChunk, LexicalTerm


async def synchronize_document(db: AsyncSession, tenant_id: str, document_id: str) -> None:
    """Idempotent publication inside the activation transaction or an outbox replay."""
    ids = select(DocumentChunk.chunk_id).where(
        DocumentChunk.tenant_id == tenant_id, DocumentChunk.document_id == document_id
    )
    await db.execute(delete(LexicalTerm).where(LexicalTerm.chunk_id.in_(ids)))
    await db.execute(delete(LexicalChunk).where(LexicalChunk.chunk_id.in_(ids)))
    rows = (await db.execute(
        select(DocumentChunk, DocumentVersion.index_generation)
        .join(DocumentVersion, DocumentVersion.id == DocumentChunk.document_version_id)
        .where(DocumentChunk.chunk_id.in_(ids))
    )).all()
    for chunk, generation in rows:
        for variant, value in (("original", chunk.original_text), ("contextual", chunk.contextualized_text)):
            counts = Counter(t for t in tokenize_bm25(value) if len(t) <= 512)
            identity = dict(chunk_id=chunk.chunk_id, variant=variant, index_generation=generation, tenant_id=tenant_id)
            db.add(LexicalChunk(**identity, token_count=max(1, sum(counts.values())), text_lower=value.lower()))
            db.add_all([LexicalTerm(**identity, term=t, frequency=f) for t, f in counts.items()])
    await db.flush()


async def search_bm25(db: AsyncSession, *, query: str, tenant_id: str,
                      authorized_doc_ids: set[str], variant: str, generation: str,
                      top_k: int) -> list[BM25Hit]:
    terms = sorted(set(tokenize_bm25(query, expand_synonyms=True)))
    if not terms or not authorized_doc_ids:
        return []
    rows = (await db.execute(text("""
        WITH corpus AS MATERIALIZED (
          SELECT l.chunk_id, l.token_count, l.text_lower, c.document_id
          FROM lexical_chunks l
          JOIN document_chunks c ON c.chunk_id=l.chunk_id AND c.tenant_id=l.tenant_id
          JOIN document_versions v ON v.id=c.document_version_id
          JOIN documents d ON d.id=c.document_id
          WHERE l.tenant_id=:tenant AND l.variant=:variant AND l.index_generation=:generation
            AND v.index_generation=:generation AND v.is_active AND v.version_number=d.active_version
            AND NOT d.is_deleted AND d.status='READY'
        ), stats AS (
          SELECT count(*)::float AS n, greatest(avg(token_count), 1) AS avgdl FROM corpus
        ), postings AS MATERIALIZED (
          SELECT t.chunk_id, t.term, t.frequency FROM lexical_terms t JOIN corpus c USING(chunk_id)
          WHERE t.tenant_id=:tenant AND t.variant=:variant AND t.index_generation=:generation
            AND t.term=ANY(:terms)
        ), df AS (
          SELECT term, count(*)::float AS n FROM postings GROUP BY term
        )
        SELECT c.chunk_id, sum(ln(1 + (s.n-df.n+0.5)/(df.n+0.5)) *
          (p.frequency*2.5)/(p.frequency+1.5*(0.25+0.75*c.token_count/s.avgdl))) *
          CASE WHEN :phrase_boost AND strpos(c.text_lower,:phrase)>0 THEN 1.25 ELSE 1 END AS score,
          array_agg(p.term ORDER BY p.term) AS terms
        FROM corpus c JOIN postings p USING(chunk_id) JOIN df USING(term) CROSS JOIN stats s
        WHERE c.document_id=ANY(:docs)
        GROUP BY c.chunk_id,c.text_lower ORDER BY score DESC,c.chunk_id LIMIT :limit
    """), {"tenant": tenant_id, "variant": variant, "generation": generation, "terms": terms,
            "docs": sorted(authorized_doc_ids), "limit": top_k, "phrase": query.strip().lower(),
            "phrase_boost": len(query.strip()) >= 6 and " " in query.strip()})).all()
    return [BM25Hit(str(cid), round(float(score), 6), i, list(matched))
            for i, (cid, score, matched) in enumerate(rows, 1)]
