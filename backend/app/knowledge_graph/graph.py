"""Optional tenant-isolated, active-revision-aware Knowledge Graph."""

from __future__ import annotations

import re
from collections import deque
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Document, DocumentStatus, KGEntity, KGRelation

_CODE_RE = re.compile(r"\b(?:[A-Z]{2,6}[-_]\d{1,6}[A-Z0-9-]*|[A-Z]{2,6}\d{2,6})\b")
_REL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("DEPENDS_ON", re.compile(r"\b([A-Z][A-Za-z0-9\-_]{2,25})\s+(?:depends on|requires|relies on)\s+([A-Z][A-Za-z0-9\-_]{2,25})\b")),
    ("TRIGGERS", re.compile(r"\b([A-Z][A-Za-z0-9\-_]{2,25})\s+(?:triggers|causes|activates)\s+([A-Z][A-Za-z0-9\-_]{2,25})\b")),
    ("CONTAINS", re.compile(r"\b([A-Z][A-Za-z0-9\-_]{2,25})\s+(?:contains|includes|feeds)\s+([A-Z][A-Za-z0-9\-_]{2,25})\b")),
    ("MITIGATED_BY", re.compile(r"\b([A-Z][A-Za-z0-9\-_]{2,25})\s+(?:mitigated by|resolved by|uses)\s+([A-Z][A-Za-z0-9\-_]{2,25})\b")),
]


def extract_entities_and_relations(text: str) -> tuple[list[tuple[str, str]], list[tuple[str, str, str, str]]]:
    entities: list[tuple[str, str]] = []
    seen_e: set[str] = set()
    for code in _CODE_RE.findall(text):
        norm = code.lower()
        if norm not in seen_e:
            seen_e.add(norm)
            etype = "asset_or_code"
            if code.upper().startswith(("SOP", "POL", "DOC", "RFC")):
                etype = "document_ref"
            elif code.upper().startswith(("ALM", "ERR", "INC")):
                etype = "alarm_or_incident"
            entities.append((code, etype))

    relations: list[tuple[str, str, str, str]] = []
    for sent in re.split(r"(?<=[.!?])\s+|\n", text):
        clean = sent.strip()
        if len(clean) < 12:
            continue
        for rel_type, pat in _REL_PATTERNS:
            for src, dst in pat.findall(clean):
                if src.lower() != dst.lower():
                    relations.append((src, rel_type, dst, clean[:220]))
                    for tok in (src, dst):
                        if tok.lower() not in seen_e:
                            seen_e.add(tok.lower())
                            entities.append((tok, "concept"))
    return entities[:30], relations[:20]


async def index_chunk_into_kg(
    db: AsyncSession,
    *,
    tenant_id: str,
    document_id: str,
    document_version: int = 1,
    chunk_id: str,
    original_text: str,
) -> tuple[int, int]:
    """Persist version-scoped extracted entities and source-grounded unverified relations."""
    entities, relations = extract_entities_and_relations(original_text)
    if not entities and not relations:
        return 0, 0

    ent_map: dict[str, KGEntity] = {}
    for name, etype in entities:
        norm = name.lower()
        existing = (
            await db.execute(
                select(KGEntity).where(
                    KGEntity.tenant_id == tenant_id,
                    KGEntity.normalized_name == norm,
                    KGEntity.entity_type == etype,
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            existing = KGEntity(
                tenant_id=tenant_id,
                name=name,
                normalized_name=norm,
                entity_type=etype,
                source_document_ids=[document_id],
            )
            db.add(existing)
            await db.flush()
        elif document_id not in (existing.source_document_ids or []):
            existing.source_document_ids = [*existing.source_document_ids, document_id]
        ent_map[norm] = existing

    rel_count = 0
    seen_rel: set[tuple[str, str, str]] = set()
    for src_name, rel_type, dst_name, excerpt in relations:
        key = (src_name.lower(), rel_type, dst_name.lower())
        if key in seen_rel:
            continue
        seen_rel.add(key)
        src_e = ent_map.get(src_name.lower())
        dst_e = ent_map.get(dst_name.lower())
        if src_e and dst_e:
            db.add(
                KGRelation(
                    tenant_id=tenant_id,
                    source_entity_id=src_e.id,
                    target_entity_id=dst_e.id,
                    relation_type=rel_type,
                    document_id=document_id,
                    document_version=document_version,
                    chunk_id=chunk_id,
                    evidence_excerpt=excerpt,
                    verified=False,
                )
            )
            rel_count += 1
    await db.flush()
    return len(ent_map), rel_count


async def remove_stale_kg_versions(
    db: AsyncSession, *, tenant_id: str, document_id: str, active_version: int
) -> None:
    """Purge historical KG relations belonging to superseded revisions of a document."""
    await db.execute(
        delete(KGRelation).where(
            KGRelation.tenant_id == tenant_id,
            KGRelation.document_id == document_id,
            KGRelation.document_version != active_version,
        )
    )
    await db.flush()


async def remove_document_from_kg(db: AsyncSession, *, tenant_id: str, document_id: str) -> None:
    await db.execute(
        delete(KGRelation).where(KGRelation.tenant_id == tenant_id, KGRelation.document_id == document_id)
    )
    ents = (await db.execute(select(KGEntity).where(KGEntity.tenant_id == tenant_id))).scalars().all()
    for ent in ents:
        if document_id in (ent.source_document_ids or []):
            updated = [d for d in ent.source_document_ids if d != document_id]
            if not updated:
                await db.delete(ent)
            else:
                ent.source_document_ids = updated
    await db.flush()


async def get_authorized_subgraph(
    db: AsyncSession,
    *,
    tenant_id: str,
    authorized_doc_ids: set[str],
    seed_entity: str | None = None,
    max_hops: int = 2,
    limit: int = 80,
) -> dict[str, Any]:
    """Return tenant-, permission-, and active-revision-scoped KG subgraph with BFS traversal."""
    if not authorized_doc_ids:
        return {"nodes": [], "edges": [], "note": "No authorized documents available for graph traversal."}

    # Join Document to guarantee ONLY active READY revision relations are exposed
    rels = (
        await db.execute(
            select(KGRelation)
            .join(Document, KGRelation.document_id == Document.id)
            .where(
                KGRelation.tenant_id == tenant_id,
                KGRelation.document_id.in_(authorized_doc_ids),
                Document.is_deleted.is_(False),
                Document.status == DocumentStatus.READY.value,
                KGRelation.document_version == Document.active_version,
            )
        )
    ).scalars().all()

    ents = (await db.execute(select(KGEntity).where(KGEntity.tenant_id == tenant_id))).scalars().all()
    ent_by_id = {e.id: e for e in ents if set(e.source_document_ids or []) & authorized_doc_ids}
    filtered_rels = [r for r in rels if r.source_entity_id in ent_by_id and r.target_entity_id in ent_by_id]

    if seed_entity:
        seed_norm = seed_entity.strip().lower()
        seeds = {eid for eid, e in ent_by_id.items() if seed_norm in e.normalized_name}
        adj: dict[str, set[str]] = {}
        for r in filtered_rels:
            adj.setdefault(r.source_entity_id, set()).add(r.target_entity_id)
            adj.setdefault(r.target_entity_id, set()).add(r.source_entity_id)
        visited: set[str] = set(seeds)
        q: deque[tuple[str, int]] = deque((s, 0) for s in seeds)
        while q:
            cur, depth = q.popleft()
            if depth >= max_hops:
                continue
            for nxt in adj.get(cur, set()):
                if nxt not in visited:
                    visited.add(nxt)
                    q.append((nxt, depth + 1))
        filtered_rels = [
            r for r in filtered_rels if r.source_entity_id in visited and r.target_entity_id in visited
        ]
        ent_by_id = {eid: e for eid, e in ent_by_id.items() if eid in visited}

    nodes = [
        {
            "id": e.id,
            "name": e.name,
            "entity_type": e.entity_type,
            "source_doc_count": len(set(e.source_document_ids or []) & authorized_doc_ids),
        }
        for e in list(ent_by_id.values())[:limit]
    ]
    node_ids = {n["id"] for n in nodes}
    edges = [
        {
            "id": r.id,
            "source": r.source_entity_id,
            "target": r.target_entity_id,
            "relation_type": r.relation_type,
            "document_id": r.document_id,
            "document_version": r.document_version,
            "chunk_id": r.chunk_id,
            "evidence_excerpt": r.evidence_excerpt,
            "verified": r.verified,
        }
        for r in filtered_rels
        if r.source_entity_id in node_ids and r.target_entity_id in node_ids
    ][: limit * 2]
    return {
        "nodes": nodes,
        "edges": edges,
        "note": "Extracted relations reflect active READY document revisions only; verified=false pending human review.",
    }
