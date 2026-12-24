"""Process-wide synchronized index hub hydrated deterministically from the database."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.indexing.bm25 import BM25InvertedIndex
from app.indexing.vector_index import InMemoryVectorIndex
from app.models.entities import (
    Document,
    DocumentChunk,
    DocumentStatus,
    DocumentVersion,
    EmbeddingRecord,
)


class IndexManager:
    """Maintains synchronized Standard & Contextual BM25 and Dense Vector indexes."""

    def __init__(self) -> None:
        self.bm25_standard = BM25InvertedIndex()
        self.bm25_contextual = BM25InvertedIndex()
        self.vector_standard = InMemoryVectorIndex(metric="cosine")
        self.vector_contextual = InMemoryVectorIndex(metric="cosine")
        self._hydrated = False

    def clear(self) -> None:
        self.bm25_standard.clear()
        self.bm25_contextual.clear()
        self.vector_standard.clear()
        self.vector_contextual.clear()
        self._hydrated = False

    def remove_document(self, tenant_id: str, document_id: str) -> None:
        self.bm25_standard.remove_document(tenant_id, document_id)
        self.bm25_contextual.remove_document(tenant_id, document_id)
        self.vector_standard.remove_document(tenant_id, document_id)
        self.vector_contextual.remove_document(tenant_id, document_id)

    def index_chunk(
        self,
        *,
        chunk_id: str,
        tenant_id: str,
        document_id: str,
        original_text: str,
        contextualized_text: str,
        model_version: str,
        standard_vector: list[float] | None = None,
        contextual_vector: list[float] | None = None,
    ) -> None:
        self.bm25_standard.add_chunk(chunk_id, original_text, tenant_id=tenant_id, document_id=document_id)
        self.bm25_contextual.add_chunk(chunk_id, contextualized_text, tenant_id=tenant_id, document_id=document_id)
        if standard_vector is not None:
            self.vector_standard.add(
                chunk_id, standard_vector, tenant_id=tenant_id, document_id=document_id, model_version=model_version
            )
        if contextual_vector is not None:
            self.vector_contextual.add(
                chunk_id, contextual_vector, tenant_id=tenant_id, document_id=document_id, model_version=model_version
            )

    async def hydrate_from_db(self, db: AsyncSession, force: bool = False) -> int:
        if self._hydrated and not force:
            return len(self.bm25_contextual)
        self.clear()
        stmt = (
            select(DocumentChunk)
            .join(DocumentVersion, DocumentChunk.document_version_id == DocumentVersion.id)
            .join(Document, DocumentChunk.document_id == Document.id)
            .where(
                Document.is_deleted.is_(False),
                Document.status == DocumentStatus.READY.value,
                DocumentVersion.is_active.is_(True),
            )
        )
        chunks = (await db.execute(stmt)).scalars().all()
        if not chunks:
            self._hydrated = True
            return 0
        chunk_ids = [c.chunk_id for c in chunks]
        emb_stmt = select(EmbeddingRecord).where(EmbeddingRecord.chunk_id.in_(chunk_ids))
        embs = (await db.execute(emb_stmt)).scalars().all()
        emb_map: dict[tuple[str, str], EmbeddingRecord] = {(e.chunk_id, e.variant): e for e in embs}

        for ch in chunks:
            std_e = emb_map.get((ch.chunk_id, "original"))
            ctx_e = emb_map.get((ch.chunk_id, "contextual"))
            self.index_chunk(
                chunk_id=ch.chunk_id,
                tenant_id=ch.tenant_id,
                document_id=ch.document_id,
                original_text=ch.original_text,
                contextualized_text=ch.contextualized_text,
                model_version=(ctx_e.model_version if ctx_e else ch.embedding_model_version),
                standard_vector=std_e.vector_json if std_e else None,
                contextual_vector=ctx_e.vector_json if ctx_e else None,
            )
        self._hydrated = True
        return len(chunks)

    def stats(self) -> dict[str, int]:
        return {
            "bm25_standard_chunks": len(self.bm25_standard),
            "bm25_contextual_chunks": len(self.bm25_contextual),
            "vector_standard_chunks": len(self.vector_standard),
            "vector_contextual_chunks": len(self.vector_contextual),
        }


_index_manager = IndexManager()


def get_index_manager() -> IndexManager:
    return _index_manager
