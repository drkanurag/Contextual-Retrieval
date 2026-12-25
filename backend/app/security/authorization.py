"""Central pre-retrieval authorization policy engine.

Uniformly enforces tenant isolation, RBAC, and document-level read/write/admin
grants across documents, jobs, failures, conversations, citations, feedback,
knowledge graph edges, and retrieval traces.
"""

from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError
from app.models.entities import (
    Citation,
    Conversation,
    Document,
    DocumentChunk,
    DocumentPermission,
    DocumentStatus,
    DocumentVersion,
    IngestionJob,
    Message,
    RetrievalRun,
    RoleName,
    Tenant,
    User,
)

_LEVEL_ORDER = {"read": 1, "write": 2, "admin": 3}


def is_admin(user: User) -> bool:
    return bool(user.role and user.role.name == RoleName.ADMIN.value)


def can_write_documents(user: User) -> bool:
    return bool(
        user.role
        and user.role.name in (RoleName.ADMIN.value, RoleName.EDITOR.value, RoleName.ANALYST.value)
    )


def require_roles(user: User, *allowed_roles: str) -> None:
    if not user.role or user.role.name not in allowed_roles:
        raise AuthorizationError("Insufficient role permissions for this operation.")


async def get_tenant_permission_version(db: AsyncSession, tenant_id: str) -> int:
    stmt = select(Tenant.permission_version).where(Tenant.id == tenant_id)
    val = (await db.execute(stmt)).scalar_one_or_none()
    return int(val or 1)


async def bump_tenant_permission_version(db: AsyncSession, tenant_id: str) -> int:
    stmt = (
        update(Tenant)
        .where(Tenant.id == tenant_id)
        .values(permission_version=Tenant.permission_version + 1)
        .returning(Tenant.permission_version)
    )
    val = (await db.execute(stmt)).scalar_one_or_none()
    return int(val or 1)


async def _has_document_grant(
    db: AsyncSession, user: User, document: Document, min_level: str
) -> bool:
    role_name = user.role.name if user.role else ""
    min_rank = _LEVEL_ORDER[min_level]
    perm_stmt = select(DocumentPermission).where(
        DocumentPermission.document_id == document.id,
        DocumentPermission.tenant_id == user.tenant_id,
    )
    perms = (await db.execute(perm_stmt)).scalars().all()
    for p in perms:
        principal_match = (p.principal_type == "user" and p.principal_id == user.id) or (
            p.principal_type == "role" and p.principal_id == role_name
        )
        if principal_match and _LEVEL_ORDER.get(p.access_level, 0) >= min_rank:
            return True
    return False


async def can_read_document(db: AsyncSession, user: User, document: Document) -> bool:
    if document.is_deleted or document.tenant_id != user.tenant_id:
        return False
    if is_admin(user) or document.owner_id == user.id or document.visibility == "tenant":
        return True
    if document.visibility == "private":
        return False
    return await _has_document_grant(db, user, document, "read")


async def user_can_read_document(db: AsyncSession, user: User, document: Document) -> bool:
    """Alias preserved for backwards compatibility."""
    return await can_read_document(db, user, document)


async def can_write_document(db: AsyncSession, user: User, document: Document) -> bool:
    if document.is_deleted or document.tenant_id != user.tenant_id:
        return False
    if is_admin(user) or document.owner_id == user.id:
        return True
    if user.role and user.role.name == RoleName.VIEWER.value:
        return False
    return await _has_document_grant(db, user, document, "write")


async def can_delete_document(db: AsyncSession, user: User, document: Document) -> bool:
    if document.is_deleted or document.tenant_id != user.tenant_id:
        return False
    if is_admin(user) or document.owner_id == user.id:
        return True
    return await _has_document_grant(db, user, document, "admin")


async def can_manage_document_permissions(
    db: AsyncSession, user: User, document: Document
) -> bool:
    if document.is_deleted or document.tenant_id != user.tenant_id:
        return False
    if is_admin(user) or document.owner_id == user.id:
        return True
    return await _has_document_grant(db, user, document, "admin")


async def can_view_ingestion_job(db: AsyncSession, user: User, job: IngestionJob) -> bool:
    if job.tenant_id != user.tenant_id:
        return False
    if is_admin(user):
        return True
    doc = (await db.execute(select(Document).where(Document.id == job.document_id))).scalar_one_or_none()
    if doc is None:
        return False
    return await can_read_document(db, user, doc)


async def can_cancel_ingestion_job(db: AsyncSession, user: User, job: IngestionJob) -> bool:
    if job.tenant_id != user.tenant_id:
        return False
    if is_admin(user):
        return True
    doc = (await db.execute(select(Document).where(Document.id == job.document_id))).scalar_one_or_none()
    if doc is None:
        return False
    return await can_write_document(db, user, doc)


async def can_view_conversation(user: User, conversation: Conversation) -> bool:
    return conversation.tenant_id == user.tenant_id and (
        conversation.user_id == user.id or is_admin(user)
    )


async def can_append_to_conversation(user: User, conversation: Conversation) -> bool:
    """Only the active conversation owner may append new messages (admins have view-only audit access)."""
    return (
        user.tenant_id == conversation.tenant_id
        and conversation.user_id == user.id
        and bool(user.is_active)
    )


async def can_view_retrieval_trace(user: User, run: RetrievalRun) -> bool:
    return run.tenant_id == user.tenant_id and (run.user_id == user.id or is_admin(user))


async def can_submit_feedback(
    db: AsyncSession,
    user: User,
    *,
    message_id: str | None = None,
    retrieval_run_id: str | None = None,
) -> bool:
    if message_id:
        msg = (await db.execute(select(Message).where(Message.id == message_id))).scalar_one_or_none()
        if msg is None or msg.tenant_id != user.tenant_id:
            return False
        conv = (
            await db.execute(select(Conversation).where(Conversation.id == msg.conversation_id))
        ).scalar_one_or_none()
        if conv is None or not await can_view_conversation(user, conv):
            return False
    if retrieval_run_id:
        run = (
            await db.execute(select(RetrievalRun).where(RetrievalRun.id == retrieval_run_id))
        ).scalar_one_or_none()
        if run is None or not await can_view_retrieval_trace(user, run):
            return False
    return True


async def resolve_authorized_document_ids(
    db: AsyncSession,
    user: User,
    *,
    requested_document_ids: list[str] | None = None,
    ready_only: bool = True,
) -> list[str]:
    """Resolve the exact list of document IDs the authenticated user is authorized to read.

    Enforces fail-closed tenant isolation and document-level visibility/ACL checks
    *before* any vector search, BM25 search, KG traversal, or cache lookup occurs.
    """
    stmt = select(Document).where(
        Document.tenant_id == user.tenant_id,
        Document.is_deleted.is_(False),
    )
    if ready_only:
        stmt = stmt.where(Document.status == DocumentStatus.READY.value, Document.active_version >= 1)
    if requested_document_ids is not None:
        if not requested_document_ids:
            return []
        stmt = stmt.where(Document.id.in_(requested_document_ids))

    docs = (await db.execute(stmt)).scalars().all()
    if not docs:
        return []

    if is_admin(user):
        return [d.id for d in docs]

    doc_ids = [d.id for d in docs]
    perm_stmt = select(DocumentPermission).where(
        DocumentPermission.tenant_id == user.tenant_id,
        DocumentPermission.document_id.in_(doc_ids),
    )
    perms = (await db.execute(perm_stmt)).scalars().all()
    perms_by_doc: dict[str, list[DocumentPermission]] = {}
    for p in perms:
        perms_by_doc.setdefault(p.document_id, []).append(p)

    role_name = user.role.name if user.role else ""
    authorized: list[str] = []
    for doc in docs:
        if doc.visibility == "tenant" or doc.owner_id == user.id:
            authorized.append(doc.id)
            continue
        if doc.visibility == "private":
            continue
        doc_perms = perms_by_doc.get(doc.id, [])
        if any(
            (p.principal_type == "user" and p.principal_id == user.id)
            or (p.principal_type == "role" and p.principal_id == role_name)
            for p in doc_perms
        ):
            authorized.append(doc.id)

    return authorized


async def resolve_active_chunk_revisions(
    db: AsyncSession,
    tenant_id: str,
    citations: list[Citation],
) -> set[tuple[str, int, str]]:
    """Return `(document_id, document_version, chunk_id)` tuples still active on READY revisions."""
    chunk_ids = list({c.chunk_id for c in citations if c.chunk_id})
    if not chunk_ids:
        return set()
    rows = (
        await db.execute(
            select(
                DocumentChunk.document_id,
                DocumentChunk.document_version,
                DocumentChunk.chunk_id,
            )
            .join(DocumentVersion, DocumentChunk.document_version_id == DocumentVersion.id)
            .join(Document, DocumentChunk.document_id == Document.id)
            .where(
                DocumentChunk.tenant_id == tenant_id,
                DocumentChunk.chunk_id.in_(chunk_ids),
                Document.is_deleted.is_(False),
                Document.status == DocumentStatus.READY.value,
                DocumentVersion.is_active.is_(True),
                DocumentVersion.version_number == Document.active_version,
            )
        )
    ).all()
    return {(str(r[0]), int(r[1]), str(r[2])) for r in rows}


async def filter_and_redact_historical_message(
    *,
    authorized_doc_ids: set[str],
    content: str,
    citations: list[Citation],
    role: str,
    active_revisions: set[tuple[str, int, str]] | None = None,
    evidence_status: str | None = None,
) -> tuple[str, list[dict], bool]:
    """Reauthorize historical citations by document AND revision, redacting revoked/superseded/uncited answers."""
    if role != "assistant":
        return content, [], False

    if not citations:
        # Only retain explicit abstentions with no source claims; redact uncited provenance-less answers.
        if evidence_status == "INSUFFICIENT_EVIDENCE":
            return content, [], False
        redacted_text = (
            "[Content redacted: historical assistant message lacks verifiable source provenance.]"
        )
        return redacted_text, [], True

    revoked = [
        c
        for c in citations
        if c.document_id not in authorized_doc_ids
        or (
            active_revisions is not None
            and (c.document_id, int(c.document_version), c.chunk_id) not in active_revisions
        )
    ]
    if revoked:
        # Fail closed: do NOT leave restricted or superseded source facts inside historical answer text!
        redacted_text = (
            "[Content redacted: one or more source document revisions referenced in this historical answer "
            "have been deleted, replaced, or are no longer within your current authorization scope.]"
        )
        return redacted_text, [], True

    safe_cits = [
        {
            "source_id": c.source_id,
            "chunk_id": c.chunk_id,
            "document_id": c.document_id,
            "document_version": c.document_version,
            "title": c.title,
            "page_number": c.page_number,
            "section": c.section,
            "original_excerpt": c.original_excerpt,
            "source_location": c.source_location,
            "verified": c.verified,
        }
        for c in citations
    ]
    return content, safe_cits, False
