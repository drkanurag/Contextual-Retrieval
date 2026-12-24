"""Pre-retrieval tenant and document-level authorization policy engine."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthorizationError
from app.models.entities import Document, DocumentPermission, DocumentStatus, RoleName, Tenant, User


def is_admin(user: User) -> bool:
    return bool(user.role and user.role.name == RoleName.ADMIN.value)


def can_write_documents(user: User) -> bool:
    return bool(user.role and user.role.name in (RoleName.ADMIN.value, RoleName.EDITOR.value, RoleName.ANALYST.value))


def require_roles(user: User, *allowed_roles: str) -> None:
    if not user.role or user.role.name not in allowed_roles:
        raise AuthorizationError("Insufficient role permissions for this operation.")


async def get_tenant_permission_version(db: AsyncSession, tenant_id: str) -> int:
    stmt = select(Tenant.permission_version).where(Tenant.id == tenant_id)
    val = (await db.execute(stmt)).scalar_one_or_none()
    return int(val or 1)


async def bump_tenant_permission_version(db: AsyncSession, tenant_id: str) -> int:
    stmt = select(Tenant).where(Tenant.id == tenant_id)
    tenant = (await db.execute(stmt)).scalar_one_or_none()
    if tenant is None:
        return 1
    tenant.permission_version += 1
    await db.flush()
    return tenant.permission_version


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
        if doc.visibility == "tenant":
            authorized.append(doc.id)
            continue
        if doc.owner_id == user.id:
            authorized.append(doc.id)
            continue
        if doc.visibility == "private":
            continue
        # Restricted: require explicit user or role grant
        doc_perms = perms_by_doc.get(doc.id, [])
        if any(
            (p.principal_type == "user" and p.principal_id == user.id)
            or (p.principal_type == "role" and p.principal_id == role_name)
            for p in doc_perms
        ):
            authorized.append(doc.id)

    return authorized


async def user_can_read_document(db: AsyncSession, user: User, document: Document) -> bool:
    if document.is_deleted or document.tenant_id != user.tenant_id:
        return False
    if is_admin(user) or document.owner_id == user.id or document.visibility == "tenant":
        return True
    if document.visibility == "private":
        return False
    role_name = user.role.name if user.role else ""
    perm_stmt = select(DocumentPermission).where(
        DocumentPermission.document_id == document.id,
        DocumentPermission.tenant_id == user.tenant_id,
    )
    perms = (await db.execute(perm_stmt)).scalars().all()
    return any(
        (p.principal_type == "user" and p.principal_id == user.id)
        or (p.principal_type == "role" and p.principal_id == role_name)
        for p in perms
    )
