"""Versioned REST API routes for the Contextual Retrieval AI Platform (`/api/v1`)."""

from __future__ import annotations

import asyncio
import json
import mimetypes
import time
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Header,
    Query,
    Response,
    UploadFile,
)
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, require_admin
from app.config.settings import get_settings
from app.core.cache import get_cache
from app.core.database import check_db_health, get_db
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    NotFoundError,
    UnsupportedFeatureError,
    ValidationAppError,
)
from app.core.hashing import sha256_bytes
from app.evaluation.metrics import CorpusDoc, EvalItem, run_ablation_benchmark
from app.generation.engine import generate_grounded_answer
from app.indexing.manager import get_index_manager
from app.knowledge_graph.graph import get_authorized_subgraph, remove_document_from_kg
from app.models.entities import (
    AuditLog,
    Citation,
    Conversation,
    Document,
    DocumentChunk,
    DocumentPermission,
    DocumentStatus,
    DocumentVersion,
    EvaluationDataset,
    EvaluationRun,
    Feedback,
    IngestionFailure,
    IngestionJob,
    Message,
    ModelVersion,
    PromptVersion,
    Role,
    RoleName,
    Tenant,
    User,
)
from app.monitoring.metrics import (
    CITATION_FAILURES_TOTAL,
    PERMISSION_DENIALS_TOTAL,
    render_prometheus_metrics,
)
from app.schemas.api import (
    ChunkSummary,
    CitationResponse,
    ConversationCreateRequest,
    DocumentListResponse,
    DocumentSummary,
    DocumentVersionSummary,
    EvaluationRunRequest,
    FeedbackRequest,
    JobSummary,
    LoginRequest,
    QueryRequest,
    QueryResponse,
    RegisterRequest,
    ReindexRequest,
    SearchHitResponse,
    SearchRequest,
    SearchResponse,
    StructuredQueryRequest,
    TokenResponse,
    UpdatePermissionsRequest,
    UserSummary,
)
from app.security.audit import record_audit_event
from app.security.auth import create_access_token, hash_password, verify_password
from app.security.authorization import (
    bump_tenant_permission_version,
    can_write_documents,
    is_admin,
    resolve_authorized_document_ids,
    user_can_read_document,
)
from app.security.guards import validate_upload_file
from app.services.retrieval_service import execute_retrieval_pipeline
from app.storage.object_store import get_object_storage
from app.structured_retrieval.sql_engine import ALLOWED_TEMPLATES, execute_structured_query
from app.workers.ingestion_worker import process_ingestion_job

api_router = APIRouter()
health_router = APIRouter()


def _to_user_summary(user: User) -> UserSummary:
    return UserSummary(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        tenant_id=user.tenant_id,
        role=user.role.name if user.role else RoleName.VIEWER.value,
        is_active=user.is_active,
    )


def _to_doc_summary(doc: Document) -> DocumentSummary:
    return DocumentSummary(
        id=doc.id,
        source_id=doc.source_id,
        title=doc.title,
        filename=doc.filename,
        mime_type=doc.mime_type,
        file_extension=doc.file_extension,
        file_size_bytes=doc.file_size_bytes,
        language=doc.language,
        domain_tag=doc.domain_tag,
        visibility=doc.visibility,
        status=doc.status,
        active_version=doc.active_version,
        latest_version=doc.latest_version,
        chunk_count=doc.chunk_count,
        page_count=doc.page_count,
        content_hash=doc.content_hash,
        quality_report=doc.quality_report_json or {},
        error_message=doc.error_message,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


def _to_job_summary(job: IngestionJob) -> JobSummary:
    return JobSummary(
        id=job.id,
        document_id=job.document_id,
        document_version_id=job.document_version_id,
        status=job.status,
        stage_progress=job.stage_progress,
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        cancel_requested=job.cancel_requested,
        stage_timings=job.stage_timings_json or {},
        error_message=job.error_message,
        started_at=job.started_at,
        completed_at=job.completed_at,
        created_at=job.created_at,
    )


# ---------------------------------------------------------------------------
# Health & Metrics
# ---------------------------------------------------------------------------


@health_router.get("/health/live", tags=["Health"])
async def health_live() -> dict[str, str]:
    return {"status": "alive"}


@health_router.get("/health/ready", tags=["Health"])
async def health_ready(response: Response) -> dict[str, Any]:
    db_ok, db_msg = await check_db_health()
    idx_stats = get_index_manager().stats()
    ready = db_ok
    if not ready:
        response.status_code = 503
    return {
        "status": "ready" if ready else "degraded",
        "database": {"ok": db_ok, "detail": db_msg},
        "indexes": idx_stats,
    }


@health_router.get("/metrics", tags=["Monitoring"])
async def prometheus_metrics(_admin: User = Depends(require_admin)) -> Response:
    body, content_type = render_prometheus_metrics()
    return Response(content=body, media_type=content_type)


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


@api_router.post("/auth/login", response_model=TokenResponse, tags=["Auth"])
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    email = payload.email.strip().lower()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise AuthenticationError("Invalid email or password.", code="invalid_credentials")
    settings = get_settings()
    role_name = user.role.name if user.role else RoleName.VIEWER.value
    token = create_access_token(user_id=user.id, tenant_id=user.tenant_id, role=role_name, email=user.email)
    await record_audit_event(db, tenant_id=user.tenant_id, actor_user_id=user.id, action="auth.login", resource_type="user", resource_id=user.id)
    await db.commit()
    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.access_token_expire_minutes,
        user=_to_user_summary(user),
    )


@api_router.post("/auth/register", response_model=TokenResponse, status_code=201, tags=["Auth"])
async def register(payload: RegisterRequest, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    settings = get_settings()
    email = payload.email.strip().lower()
    if len(payload.password) < settings.password_min_length:
        raise ValidationAppError(f"Password must be at least {settings.password_min_length} characters.")
    existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing is not None:
        raise ConflictError("An account with this email already exists.")
    tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default-tenant"))).scalar_one_or_none()
    role = (await db.execute(select(Role).where(Role.name == RoleName.ANALYST.value))).scalar_one_or_none()
    if tenant is None or role is None:
        raise ValidationAppError("Workspace is not initialized yet.")
    user = User(
        tenant_id=tenant.id,
        role_id=role.id,
        email=email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(user)
    await db.flush()
    await record_audit_event(db, tenant_id=tenant.id, actor_user_id=user.id, action="auth.register", resource_type="user", resource_id=user.id)
    await db.commit()
    await db.refresh(user)
    token = create_access_token(user_id=user.id, tenant_id=user.tenant_id, role=role.name, email=user.email)
    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.access_token_expire_minutes,
        user=_to_user_summary(user),
    )


@api_router.get("/auth/me", response_model=UserSummary, tags=["Auth"])
async def auth_me(user: User = Depends(get_current_user)) -> UserSummary:
    return _to_user_summary(user)


# ---------------------------------------------------------------------------
# Documents & Ingestion Jobs
# ---------------------------------------------------------------------------


@api_router.post("/documents/upload", status_code=202, tags=["Documents"])
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    domain_tag: str = Form(default="general"),
    visibility: str = Form(default="tenant"),
    chunking_strategy: str | None = Form(default=None),
    chunk_size: int | None = Form(default=None),
    chunk_overlap: int | None = Form(default=None),
    sync: bool = Form(default=False),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not can_write_documents(user):
        PERMISSION_DENIALS_TOTAL.labels(resource_type="document_upload").inc()
        raise AuthorizationError("Role does not allow uploading documents.")
    if visibility not in ("tenant", "restricted", "private"):
        raise ValidationAppError("visibility must be tenant, restricted, or private.")

    settings = get_settings()
    raw = await file.read()
    clean_name, ext = validate_upload_file(
        filename=file.filename or "document.txt",
        content=raw,
        allowed_extensions=settings.allowed_extensions_set,
        max_bytes=settings.max_upload_bytes,
    )
    content_hash = sha256_bytes(raw)
    idem_key = idempotency_key or f"{user.tenant_id}:{content_hash}:{clean_name}"

    # Duplicate check by active content hash in same tenant
    dup = (
        await db.execute(
            select(Document).where(
                Document.tenant_id == user.tenant_id,
                Document.content_hash == content_hash,
                Document.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if dup is not None and not idempotency_key:
        raise ConflictError(f"Duplicate document detected (matches '{dup.title}', id={dup.id}).")

    storage = get_object_storage(settings)
    mime = file.content_type or mimetypes.guess_type(clean_name)[0] or "application/octet-stream"
    doc = Document(
        tenant_id=user.tenant_id,
        owner_id=user.id,
        title=(title or clean_name.rsplit(".", maxsplit=1)[0]).strip()[:250],
        filename=clean_name,
        mime_type=mime,
        file_extension=ext,
        file_size_bytes=len(raw),
        content_hash=content_hash,
        storage_key="",
        domain_tag=domain_tag[:64],
        visibility=visibility,
        status=DocumentStatus.UPLOADED.value,
        latest_version=1,
        active_version=0,
    )
    db.add(doc)
    await db.flush()
    storage_key = f"{user.tenant_id}/{doc.id}/v1/{clean_name}"
    storage.put(storage_key, raw, content_type=mime)
    doc.storage_key = storage_key

    ver = DocumentVersion(
        document_id=doc.id,
        tenant_id=user.tenant_id,
        version_number=1,
        content_hash=content_hash,
        storage_key=storage_key,
        status=DocumentStatus.UPLOADED.value,
        chunking_strategy=chunking_strategy or settings.chunking_default_strategy,
        chunk_size=chunk_size or settings.chunking_default_size,
        chunk_overlap=chunk_overlap if chunk_overlap is not None else settings.chunking_default_overlap,
    )
    db.add(ver)
    await db.flush()

    job = IngestionJob(
        tenant_id=user.tenant_id,
        document_id=doc.id,
        document_version_id=ver.id,
        idempotency_key=idem_key,
        status=DocumentStatus.UPLOADED.value,
    )
    db.add(job)
    await record_audit_event(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.id,
        action="document.upload",
        resource_type="document",
        resource_id=doc.id,
        details={"filename": clean_name, "size": len(raw), "visibility": visibility},
    )
    await db.commit()

    if sync:
        await process_ingestion_job(job.id, settings)
        await db.refresh(doc)
        await db.refresh(job)
    else:
        background_tasks.add_task(process_ingestion_job, job.id, settings)

    return {"document": _to_doc_summary(doc), "job": _to_job_summary(job)}


@api_router.get("/documents", response_model=DocumentListResponse, tags=["Documents"])
async def list_documents(
    search: str | None = Query(default=None, max_length=200),
    status: str | None = Query(default=None, max_length=32),
    domain_tag: str | None = Query(default=None, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DocumentListResponse:
    auth_ids = await resolve_authorized_document_ids(db, user, ready_only=False)
    if not auth_ids:
        return DocumentListResponse(items=[], total=0, page=page, page_size=page_size)

    stmt = select(Document).where(Document.id.in_(auth_ids), Document.is_deleted.is_(False))
    if status:
        stmt = stmt.where(Document.status == status.upper())
    if domain_tag:
        stmt = stmt.where(Document.domain_tag == domain_tag)
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(Document.title.ilike(like) | Document.filename.ilike(like))

    all_docs = (await db.execute(stmt.order_by(desc(Document.created_at)))).scalars().all()
    total = len(all_docs)
    start = (page - 1) * page_size
    page_docs = all_docs[start : start + page_size]
    return DocumentListResponse(items=[_to_doc_summary(d) for d in page_docs], total=total, page=page, page_size=page_size)


@api_router.get("/documents/{doc_id}", response_model=DocumentSummary, tags=["Documents"])
async def get_document(
    doc_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DocumentSummary:
    doc = (await db.execute(select(Document).where(Document.id == doc_id, Document.is_deleted.is_(False)))).scalar_one_or_none()
    if doc is None or not await user_can_read_document(db, user, doc):
        PERMISSION_DENIALS_TOTAL.labels(resource_type="document").inc()
        raise NotFoundError("Document not found or access denied.")
    return _to_doc_summary(doc)


@api_router.get("/documents/{doc_id}/chunks", response_model=list[ChunkSummary], tags=["Documents"])
async def get_document_chunks(
    doc_id: str,
    version: int | None = Query(default=None, ge=1),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ChunkSummary]:
    doc = (await db.execute(select(Document).where(Document.id == doc_id, Document.is_deleted.is_(False)))).scalar_one_or_none()
    if doc is None or not await user_can_read_document(db, user, doc):
        raise NotFoundError("Document not found or access denied.")
    target_ver = version or doc.active_version or doc.latest_version
    chunks = (
        await db.execute(
            select(DocumentChunk)
            .where(
                DocumentChunk.document_id == doc.id,
                DocumentChunk.tenant_id == user.tenant_id,
                DocumentChunk.document_version == target_ver,
            )
            .order_by(DocumentChunk.chunk_position)
        )
    ).scalars().all()
    return [
        ChunkSummary(
            chunk_id=c.chunk_id,
            document_id=c.document_id,
            document_version=c.document_version,
            chunk_position=c.chunk_position,
            section_heading=c.section_heading,
            page_number=c.page_number,
            source_location=c.source_location,
            original_text=c.original_text,
            generated_context=c.generated_context,
            contextualized_text=c.contextualized_text,
            token_count=c.token_count,
            contains_prompt_injection_signal=c.contains_prompt_injection_signal,
        )
        for c in chunks
    ]


@api_router.get("/documents/{doc_id}/versions", response_model=list[DocumentVersionSummary], tags=["Documents"])
async def get_document_versions(
    doc_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DocumentVersionSummary]:
    doc = (await db.execute(select(Document).where(Document.id == doc_id, Document.is_deleted.is_(False)))).scalar_one_or_none()
    if doc is None or not await user_can_read_document(db, user, doc):
        raise NotFoundError("Document not found or access denied.")
    vers = (
        await db.execute(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == doc.id, DocumentVersion.tenant_id == user.tenant_id)
            .order_by(desc(DocumentVersion.version_number))
        )
    ).scalars().all()
    return [
        DocumentVersionSummary(
            id=v.id,
            version_number=v.version_number,
            status=v.status,
            is_active=v.is_active,
            chunking_strategy=v.chunking_strategy,
            chunk_size=v.chunk_size,
            chunk_overlap=v.chunk_overlap,
            embedding_model_version=v.embedding_model_version,
            contextualization_model_version=v.contextualization_model_version,
            prompt_version=v.prompt_version,
            created_at=v.created_at,
            activated_at=v.activated_at,
        )
        for v in vers
    ]


@api_router.put("/documents/{doc_id}/permissions", tags=["Documents"])
async def update_document_permissions(
    doc_id: str,
    payload: UpdatePermissionsRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    doc = (await db.execute(select(Document).where(Document.id == doc_id, Document.is_deleted.is_(False)))).scalar_one_or_none()
    if doc is None or doc.tenant_id != user.tenant_id:
        raise NotFoundError("Document not found.")
    if not (is_admin(user) or doc.owner_id == user.id):
        PERMISSION_DENIALS_TOTAL.labels(resource_type="document_permissions").inc()
        raise AuthorizationError("Only administrators or document owners may change permissions.")

    doc.visibility = payload.visibility
    await db.execute(delete(DocumentPermission).where(DocumentPermission.document_id == doc.id))
    for g in payload.grants:
        db.add(
            DocumentPermission(
                document_id=doc.id,
                tenant_id=user.tenant_id,
                principal_type=g.principal_type,
                principal_id=g.principal_id,
                access_level=g.access_level,
            )
        )
    new_pv = await bump_tenant_permission_version(db, user.tenant_id)
    await record_audit_event(
        db,
        tenant_id=user.tenant_id,
        actor_user_id=user.id,
        action="document.permissions.update",
        resource_type="document",
        resource_id=doc.id,
        details={"visibility": payload.visibility, "grant_count": len(payload.grants), "new_permission_version": new_pv},
    )
    await db.commit()
    settings = get_settings()
    get_cache(settings.cache_backend, settings.redis_url, settings.cache_default_ttl_seconds).invalidate_tenant(user.tenant_id)
    return {"document_id": doc.id, "visibility": doc.visibility, "permission_version": new_pv}


@api_router.post("/documents/{doc_id}/reindex", status_code=202, tags=["Documents"])
async def reindex_document(
    doc_id: str,
    background_tasks: BackgroundTasks,
    payload: ReindexRequest | None = None,
    sync: bool = Query(default=False),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    doc = (await db.execute(select(Document).where(Document.id == doc_id, Document.is_deleted.is_(False)))).scalar_one_or_none()
    if doc is None or not await user_can_read_document(db, user, doc):
        raise NotFoundError("Document not found or access denied.")
    if not (is_admin(user) or doc.owner_id == user.id or user.role.name == RoleName.EDITOR.value):
        raise AuthorizationError("Insufficient permissions to reindex document.")

    settings = get_settings()
    req = payload or ReindexRequest()
    next_ver_num = doc.latest_version + 1
    doc.latest_version = next_ver_num
    ver = DocumentVersion(
        document_id=doc.id,
        tenant_id=user.tenant_id,
        version_number=next_ver_num,
        content_hash=doc.content_hash,
        storage_key=doc.storage_key,
        status=DocumentStatus.UPLOADED.value,
        is_active=False,
        chunking_strategy=req.chunking_strategy or settings.chunking_default_strategy,
        chunk_size=req.chunk_size or settings.chunking_default_size,
        chunk_overlap=req.chunk_overlap if req.chunk_overlap is not None else settings.chunking_default_overlap,
    )
    db.add(ver)
    await db.flush()
    job = IngestionJob(
        tenant_id=user.tenant_id,
        document_id=doc.id,
        document_version_id=ver.id,
        idempotency_key=f"reindex:{doc.id}:v{next_ver_num}",
        status=DocumentStatus.UPLOADED.value,
    )
    db.add(job)
    await record_audit_event(db, tenant_id=user.tenant_id, actor_user_id=user.id, action="document.reindex", resource_type="document", resource_id=doc.id, details={"version": next_ver_num})
    await db.commit()

    if sync:
        await process_ingestion_job(job.id, settings)
        await db.refresh(job)
    else:
        background_tasks.add_task(process_ingestion_job, job.id, settings)
    return {"document_id": doc.id, "new_version": next_ver_num, "job": _to_job_summary(job)}


@api_router.delete("/documents/{doc_id}", tags=["Documents"])
async def delete_document(
    doc_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Delete document and cascade purge across indexes, KG, object storage, and caches."""
    doc = (await db.execute(select(Document).where(Document.id == doc_id, Document.is_deleted.is_(False)))).scalar_one_or_none()
    if doc is None or doc.tenant_id != user.tenant_id:
        raise NotFoundError("Document not found.")
    if not (is_admin(user) or doc.owner_id == user.id or user.role.name == RoleName.EDITOR.value):
        raise AuthorizationError("Insufficient permissions to delete document.")

    storage_keys = [
        v.storage_key
        for v in (await db.execute(select(DocumentVersion).where(DocumentVersion.document_id == doc.id))).scalars().all()
    ]
    await remove_document_from_kg(db, tenant_id=user.tenant_id, document_id=doc.id)
    get_index_manager().remove_document(user.tenant_id, doc.id)
    await db.delete(doc)
    await bump_tenant_permission_version(db, user.tenant_id)
    await record_audit_event(db, tenant_id=user.tenant_id, actor_user_id=user.id, action="document.delete", resource_type="document", resource_id=doc_id)
    await db.commit()

    settings = get_settings()
    storage = get_object_storage(settings)
    for sk in set(storage_keys):
        if sk:
            storage.delete(sk)
    get_cache(settings.cache_backend, settings.redis_url, settings.cache_default_ttl_seconds).invalidate_tenant(user.tenant_id)
    return {"deleted": True, "document_id": doc_id}


@api_router.get("/jobs", response_model=list[JobSummary], tags=["Jobs"])
async def list_jobs(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[JobSummary]:
    jobs = (
        await db.execute(
            select(IngestionJob)
            .where(IngestionJob.tenant_id == user.tenant_id)
            .order_by(desc(IngestionJob.created_at))
            .limit(100)
        )
    ).scalars().all()
    return [_to_job_summary(j) for j in jobs]


@api_router.get("/jobs/{job_id}", response_model=JobSummary, tags=["Jobs"])
async def get_job(
    job_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JobSummary:
    job = (
        await db.execute(select(IngestionJob).where(IngestionJob.id == job_id, IngestionJob.tenant_id == user.tenant_id))
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Ingestion job not found.")
    return _to_job_summary(job)


@api_router.post("/jobs/{job_id}/cancel", response_model=JobSummary, tags=["Jobs"])
async def cancel_job(
    job_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JobSummary:
    job = (
        await db.execute(select(IngestionJob).where(IngestionJob.id == job_id, IngestionJob.tenant_id == user.tenant_id))
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Ingestion job not found.")
    if job.status in (DocumentStatus.READY.value, DocumentStatus.FAILED.value, DocumentStatus.CANCELLED.value):
        return _to_job_summary(job)
    job.cancel_requested = True
    job.status = DocumentStatus.CANCELLED.value
    await db.commit()
    return _to_job_summary(job)


@api_router.get("/jobs-failures", tags=["Jobs"])
async def list_ingestion_failures(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(IngestionFailure)
            .where(IngestionFailure.tenant_id == user.tenant_id)
            .order_by(desc(IngestionFailure.created_at))
            .limit(50)
        )
    ).scalars().all()
    return [
        {
            "id": r.id,
            "job_id": r.job_id,
            "document_id": r.document_id,
            "stage": r.stage,
            "error_type": r.error_type,
            "error_detail": r.error_detail,
            "retryable": r.retryable,
            "quarantined": r.quarantined,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Search, Query & SSE Streaming
# ---------------------------------------------------------------------------


@api_router.post("/search", response_model=SearchResponse, tags=["Retrieval"])
async def hybrid_search(
    payload: SearchRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SearchResponse:
    out = await execute_retrieval_pipeline(
        db,
        user=user,
        query=payload.query,
        top_k=payload.top_k,
        mode=payload.mode,
        use_reranker=payload.use_reranker,
        enable_mmr=payload.enable_mmr,
        dense_weight=payload.dense_weight,
        bm25_weight=payload.bm25_weight,
        rrf_k=payload.rrf_k,
        document_ids=payload.document_ids,
    )
    return SearchResponse(
        retrieval_run_id=out.retrieval_run_id,
        query=payload.query,
        intent=out.processed_query.intent.value,
        mode=payload.mode,
        entities=out.processed_query.entities,
        exact_identifiers=out.processed_query.exact_identifiers,
        cache_hit=out.cache_hit,
        used_reranker_fallback=out.used_reranker_fallback,
        latency_ms=out.latency_ms,
        stage_latencies_ms=out.stage_latencies_ms,
        total_authorized_documents=out.total_authorized_documents,
        results=[SearchHitResponse(**{k: v for k, v in h.items() if k != "contains_injection_signal"}) for h in out.hits],
    )


async def _run_full_query(
    db: AsyncSession,
    user: User,
    payload: QueryRequest,
) -> QueryResponse:
    t0 = time.perf_counter()
    conv: Conversation | None = None
    history_turns: list[dict[str, str]] = []
    history_user_texts: list[str] = []

    if payload.conversation_id:
        conv = (
            await db.execute(
                select(Conversation).where(
                    Conversation.id == payload.conversation_id,
                    Conversation.tenant_id == user.tenant_id,
                    Conversation.user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if conv is None:
            raise NotFoundError("Conversation not found.")
        prev_msgs = (
            await db.execute(
                select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
            )
        ).scalars().all()
        for m in prev_msgs[-8:]:
            history_turns.append({"role": m.role, "content": m.content})
            if m.role == "user":
                history_user_texts.append(m.content)
    else:
        conv = Conversation(
            tenant_id=user.tenant_id,
            user_id=user.id,
            title=payload.query[:70].strip() or "New Conversation",
        )
        db.add(conv)
        await db.flush()

    user_msg = Message(
        conversation_id=conv.id,
        tenant_id=user.tenant_id,
        role="user",
        content=payload.query,
    )
    db.add(user_msg)
    await db.flush()

    ret = await execute_retrieval_pipeline(
        db,
        user=user,
        query=payload.query,
        top_k=payload.top_k,
        mode=payload.mode,
        use_reranker=payload.use_reranker,
        document_ids=payload.document_ids,
        conversation_history=history_user_texts,
    )

    gen = await generate_grounded_answer(
        query=ret.processed_query.effective_query,
        intent=ret.processed_query.intent,
        sources=ret.sources,
        conversation_history=history_turns,
    )
    if gen.rejected_citations:
        CITATION_FAILURES_TOTAL.inc(len(gen.rejected_citations))

    total_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    stage_ms = {**ret.stage_latencies_ms, "generation_ms": round(max(0.0, total_ms - ret.latency_ms), 3)}

    asst_msg = Message(
        conversation_id=conv.id,
        tenant_id=user.tenant_id,
        role="assistant",
        content=gen.answer,
        evidence_status=gen.evidence_status,
        conflicting_evidence_json=gen.conflicting_evidence,
        limitations_json=gen.limitations,
        retrieval_run_id=ret.retrieval_run_id,
        model_version=gen.model_version,
        token_usage_json=gen.token_usage,
        latency_ms=total_ms,
    )
    db.add(asst_msg)
    await db.flush()

    cit_responses: list[CitationResponse] = []
    for c in gen.citations:
        db.add(
            Citation(
                message_id=asst_msg.id,
                tenant_id=user.tenant_id,
                source_id=c.source_id,
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                document_version=c.document_version,
                title=c.title,
                page_number=c.page_number,
                section=c.section,
                original_excerpt=c.original_excerpt,
                source_location=c.source_location,
                verified=c.verified,
            )
        )
        cit_responses.append(
            CitationResponse(
                source_id=c.source_id,
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                document_version=c.document_version,
                title=c.title,
                page_number=c.page_number,
                section=c.section,
                original_excerpt=c.original_excerpt,
                source_location=c.source_location,
                verified=c.verified,
            )
        )
    await db.commit()

    return QueryResponse(
        conversation_id=conv.id,
        message_id=asst_msg.id,
        retrieval_run_id=ret.retrieval_run_id,
        query=payload.query,
        intent=ret.processed_query.intent.value,
        answer=gen.answer,
        evidence_status=gen.evidence_status,
        citations=cit_responses,
        conflicting_evidence=gen.conflicting_evidence,
        limitations=gen.limitations,
        model_version=gen.model_version,
        token_usage=gen.token_usage,
        latency_ms=total_ms,
        stage_latencies_ms=stage_ms,
        prompt_injection_flagged=ret.processed_query.prompt_injection_detected,
    )


@api_router.post("/query", response_model=QueryResponse, tags=["Retrieval"])
async def grounded_query(
    payload: QueryRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> QueryResponse:
    return await _run_full_query(db, user, payload)


@api_router.post("/query/stream", tags=["Retrieval"])
async def grounded_query_stream(
    payload: QueryRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    result = await _run_full_query(db, user, payload)

    async def event_generator() -> AsyncGenerator[str, None]:
        yield f"data: {json.dumps({'type': 'meta', 'conversation_id': result.conversation_id, 'intent': result.intent, 'evidence_status': result.evidence_status})}\n\n"
        words = result.answer.split(" ")
        chunk_buf: list[str] = []
        for idx, word in enumerate(words, start=1):
            chunk_buf.append(word)
            if len(chunk_buf) >= 5 or idx == len(words):
                text = " ".join(chunk_buf) + ("" if idx == len(words) else " ")
                chunk_buf.clear()
                yield f"data: {json.dumps({'type': 'token', 'content': text})}\n\n"
                await asyncio.sleep(0.01)
        yield f"data: {json.dumps({'type': 'final', 'payload': result.model_dump()})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# Conversations & Feedback
# ---------------------------------------------------------------------------


@api_router.get("/conversations", tags=["Conversations"])
async def list_conversations(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    convs = (
        await db.execute(
            select(Conversation)
            .where(Conversation.tenant_id == user.tenant_id, Conversation.user_id == user.id)
            .order_by(desc(Conversation.updated_at))
            .limit(50)
        )
    ).scalars().all()
    return [
        {"id": c.id, "title": c.title, "created_at": c.created_at.isoformat(), "updated_at": c.updated_at.isoformat()}
        for c in convs
    ]


@api_router.post("/conversations", status_code=201, tags=["Conversations"])
async def create_conversation(
    payload: ConversationCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conv = Conversation(tenant_id=user.tenant_id, user_id=user.id, title=payload.title)
    db.add(conv)
    await db.commit()
    return {"id": conv.id, "title": conv.title, "created_at": conv.created_at.isoformat()}


@api_router.get("/conversations/{conv_id}", tags=["Conversations"])
async def get_conversation(
    conv_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conv = (
        await db.execute(
            select(Conversation).where(
                Conversation.id == conv_id, Conversation.tenant_id == user.tenant_id, Conversation.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if conv is None:
        raise NotFoundError("Conversation not found.")
    msgs = (
        await db.execute(select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at))
    ).scalars().all()
    msg_list = []
    for m in msgs:
        cits = (await db.execute(select(Citation).where(Citation.message_id == m.id))).scalars().all()
        msg_list.append(
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "evidence_status": m.evidence_status,
                "conflicting_evidence": m.conflicting_evidence_json or [],
                "limitations": m.limitations_json or [],
                "retrieval_run_id": m.retrieval_run_id,
                "latency_ms": m.latency_ms,
                "citations": [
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
                    for c in cits
                ],
                "created_at": m.created_at.isoformat(),
            }
        )
    return {"id": conv.id, "title": conv.title, "messages": msg_list}


@api_router.post("/feedback", status_code=201, tags=["Feedback"])
async def submit_feedback(
    payload: FeedbackRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    fb = Feedback(
        tenant_id=user.tenant_id,
        user_id=user.id,
        message_id=payload.message_id,
        retrieval_run_id=payload.retrieval_run_id,
        rating=payload.rating,
        category=payload.category,
        comment=payload.comment,
    )
    db.add(fb)
    await db.commit()
    return {"id": fb.id, "rating": fb.rating, "category": fb.category, "created_at": fb.created_at.isoformat()}


@api_router.get("/feedback", tags=["Feedback"])
async def list_feedback(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(Feedback).where(Feedback.tenant_id == user.tenant_id).order_by(desc(Feedback.created_at)).limit(100)
        )
    ).scalars().all()
    return [
        {
            "id": r.id,
            "message_id": r.message_id,
            "retrieval_run_id": r.retrieval_run_id,
            "rating": r.rating,
            "category": r.category,
            "comment": r.comment,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Evaluations & Ablation Benchmarks
# ---------------------------------------------------------------------------


@api_router.post("/evaluations", status_code=201, tags=["Evaluations"])
async def run_evaluation(
    payload: EvaluationRunRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    corpus_path = Path(__file__).resolve().parents[3] / "research" / "evaluation_datasets" / "benchmark_corpus.json"
    if not corpus_path.exists():
        alt = Path("/app/research/evaluation_datasets/benchmark_corpus.json")
        if alt.exists():
            corpus_path = alt
    if not corpus_path.exists():
        raise NotFoundError("Reference evaluation corpus file not found.")

    raw = json.loads(corpus_path.read_text(encoding="utf-8"))
    corpus = [CorpusDoc(doc_id=d["doc_id"], title=d["title"], content=d["content"]) for d in raw["documents"]]
    items = [
        EvalItem(
            query_id=q["query_id"],
            query=q["query"],
            relevant_doc_ids=q.get("relevant_doc_ids", []),
            category=q.get("category", "general"),
            difficulty=q.get("difficulty", "medium"),
            answerable=q.get("answerable", True),
        )
        for q in raw["queries"]
    ]
    report = await run_ablation_benchmark(
        corpus=corpus,
        eval_items=items,
        top_k=payload.top_k,
        chunk_size=payload.chunk_size,
        chunk_overlap=payload.chunk_overlap,
    )
    ds = (
        await db.execute(select(EvaluationDataset).where(EvaluationDataset.tenant_id == user.tenant_id))
    ).scalars().first()
    run = EvaluationRun(
        tenant_id=user.tenant_id,
        dataset_id=ds.id if ds else None,
        name=payload.name,
        status="COMPLETED",
        configurations_json=[e["code"] for e in report["experiments"]],
        metrics_summary_json=report,
        detailed_results_json=report["experiments"],
        failure_cases_json=report["failure_cases"],
        dataset_version=raw.get("version", "1.0.0"),
        model_info_json=report["models"],
    )
    db.add(run)
    await db.commit()
    return {
        "id": run.id,
        "name": run.name,
        "status": run.status,
        "dataset_version": run.dataset_version,
        "created_at": run.created_at.isoformat(),
        "report": report,
    }


@api_router.get("/evaluations", tags=["Evaluations"])
async def list_evaluations(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    runs = (
        await db.execute(
            select(EvaluationRun)
            .where(EvaluationRun.tenant_id == user.tenant_id)
            .order_by(desc(EvaluationRun.created_at))
            .limit(30)
        )
    ).scalars().all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "status": r.status,
            "dataset_version": r.dataset_version,
            "model_info": r.model_info_json,
            "experiments": r.detailed_results_json,
            "created_at": r.created_at.isoformat(),
        }
        for r in runs
    ]


@api_router.get("/evaluations/{eval_id}", tags=["Evaluations"])
async def get_evaluation(
    eval_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    run = (
        await db.execute(
            select(EvaluationRun).where(EvaluationRun.id == eval_id, EvaluationRun.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if run is None:
        raise NotFoundError("Evaluation run not found.")
    return {
        "id": run.id,
        "name": run.name,
        "status": run.status,
        "dataset_version": run.dataset_version,
        "created_at": run.created_at.isoformat(),
        "report": run.metrics_summary_json,
    }


# ---------------------------------------------------------------------------
# Optional Knowledge Graph & Structured SQL / Industrial Module
# ---------------------------------------------------------------------------


@api_router.get("/knowledge-graph", tags=["Knowledge Graph"])
async def knowledge_graph_view(
    seed: str | None = Query(default=None, max_length=100),
    max_hops: int = Query(default=2, ge=1, le=4),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not get_settings().feature_knowledge_graph:
        raise UnsupportedFeatureError("Knowledge graph module is disabled.")
    auth_ids = set(await resolve_authorized_document_ids(db, user, ready_only=True))
    return await get_authorized_subgraph(db, tenant_id=user.tenant_id, authorized_doc_ids=auth_ids, seed_entity=seed, max_hops=max_hops)


@api_router.get("/structured/templates", tags=["Structured Retrieval"])
async def list_structured_templates(user: User = Depends(get_current_user)) -> dict[str, Any]:
    if not get_settings().feature_structured_sql_retrieval:
        raise UnsupportedFeatureError("Structured SQL retrieval module is disabled.")
    return {"templates": sorted(ALLOWED_TEMPLATES)}


@api_router.post("/structured/query", tags=["Structured Retrieval"])
async def run_structured_query(
    payload: StructuredQueryRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not get_settings().feature_structured_sql_retrieval:
        raise UnsupportedFeatureError("Structured SQL retrieval module is disabled.")
    return await execute_structured_query(
        db,
        tenant_id=user.tenant_id,
        template=payload.template,
        asset_code=payload.asset_code,
        priority=payload.priority,
        limit=payload.limit,
    )


# ---------------------------------------------------------------------------
# Dashboard, Monitoring & Admin Registries
# ---------------------------------------------------------------------------


@api_router.get("/dashboard/summary", tags=["Dashboard"])
async def dashboard_summary(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    auth_ids = await resolve_authorized_document_ids(db, user, ready_only=False)
    ready_count = 0
    chunk_total = 0
    if auth_ids:
        docs = (await db.execute(select(Document).where(Document.id.in_(auth_ids), Document.is_deleted.is_(False)))).scalars().all()
        ready_count = sum(1 for d in docs if d.status == DocumentStatus.READY.value)
        chunk_total = sum(d.chunk_count for d in docs)
    conv_count = int((await db.execute(select(func.count(Conversation.id)).where(Conversation.tenant_id == user.tenant_id, Conversation.user_id == user.id))).scalar() or 0)
    eval_count = int((await db.execute(select(func.count(EvaluationRun.id)).where(EvaluationRun.tenant_id == user.tenant_id))).scalar() or 0)
    fb_count = int((await db.execute(select(func.count(Feedback.id)).where(Feedback.tenant_id == user.tenant_id))).scalar() or 0)
    job_count = int((await db.execute(select(func.count(IngestionJob.id)).where(IngestionJob.tenant_id == user.tenant_id))).scalar() or 0)
    cache_stats = get_cache(settings.cache_backend, settings.redis_url, settings.cache_default_ttl_seconds).stats()
    return {
        "authorized_documents": len(auth_ids),
        "ready_documents": ready_count,
        "indexed_chunks": chunk_total,
        "conversations": conv_count,
        "evaluation_runs": eval_count,
        "feedback_items": fb_count,
        "ingestion_jobs": job_count,
        "cache": cache_stats,
        "indexes": get_index_manager().stats(),
        "providers": {
            "embedding": f"{settings.embedding_provider} ({settings.embedding_model_name})",
            "contextualizer": f"{settings.contextualizer_provider} ({settings.contextualizer_model_name})",
            "reranker": f"{settings.reranker_provider} ({settings.reranker_model_name})",
            "llm": f"{settings.llm_provider} ({settings.llm_model_name})",
        },
        "feature_flags": {
            "knowledge_graph": settings.feature_knowledge_graph,
            "structured_sql_retrieval": settings.feature_structured_sql_retrieval,
            "industrial_module": settings.feature_industrial_module,
            "query_rewriting": settings.feature_query_rewriting,
            "multimodal_ocr": settings.feature_multimodal_ocr,
        },
    }


@api_router.get("/admin/overview", tags=["Admin"])
async def admin_overview(
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    models = (await db.execute(select(ModelVersion))).scalars().all()
    prompts = (await db.execute(select(PromptVersion))).scalars().all()
    users = (await db.execute(select(User).where(User.tenant_id == admin.tenant_id))).scalars().all()
    audits = (
        await db.execute(
            select(AuditLog).where(AuditLog.tenant_id == admin.tenant_id).order_by(desc(AuditLog.created_at)).limit(50)
        )
    ).scalars().all()
    settings = get_settings()
    return {
        "models": [
            {"id": m.id, "component": m.component, "provider": m.provider, "model_name": m.model_name, "version_tag": m.version_tag, "is_active": m.is_active}
            for m in models
        ],
        "prompts": [
            {"id": p.id, "name": p.name, "version_tag": p.version_tag, "purpose": p.purpose, "is_active": p.is_active}
            for p in prompts
        ],
        "users": [_to_user_summary(u).model_dump() for u in users],
        "audit_logs": [
            {
                "id": a.id,
                "action": a.action,
                "resource_type": a.resource_type,
                "resource_id": a.resource_id,
                "outcome": a.outcome,
                "correlation_id": a.correlation_id,
                "created_at": a.created_at.isoformat(),
            }
            for a in audits
        ],
        "cache": get_cache(settings.cache_backend, settings.redis_url, settings.cache_default_ttl_seconds).stats(),
        "indexes": get_index_manager().stats(),
    }


@api_router.post("/admin/cache/clear", tags=["Admin"])
async def admin_clear_cache(admin: User = Depends(require_admin)) -> dict[str, Any]:
    settings = get_settings()
    cleared = get_cache(settings.cache_backend, settings.redis_url, settings.cache_default_ttl_seconds).invalidate_tenant(admin.tenant_id)
    return {"cleared_entries": cleared}
