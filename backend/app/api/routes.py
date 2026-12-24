"""Versioned REST & real-stage SSE API routes (`/api/v1`)."""

from __future__ import annotations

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
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, require_admin
from app.chunking.chunkers import chunk_document
from app.config.settings import get_settings
from app.contextualization.engine import LocalExtractiveContextualizer, build_contextualized_text
from app.core.cache import get_cache
from app.core.database import check_db_health, get_db, set_tenant_context
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    NotFoundError,
    UnsupportedFeatureError,
    ValidationAppError,
)
from app.core.hashing import sha256_bytes
from app.embeddings.providers import LocalHashedEmbeddingProvider, get_embedding_provider
from app.evaluation.metrics import CorpusDoc, EvalItem, run_ablation_benchmark
from app.generation.engine import generate_grounded_answer, get_llm_provider
from app.indexing.manager import IndexManager, get_index_manager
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
from app.parsing.parsers import parse_document
from app.reranking.reranker import LocalCrossScorerReranker, RerankInput, rerank_candidates
from app.retrieval.hybrid import run_hybrid_retrieval
from app.retrieval.query_processor import process_query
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
    can_cancel_ingestion_job,
    can_delete_document,
    can_manage_document_permissions,
    can_read_document,
    can_submit_feedback,
    can_view_conversation,
    can_view_ingestion_job,
    can_write_document,
    can_write_documents,
    filter_and_redact_historical_message,
    resolve_authorized_document_ids,
)
from app.security.guards import validate_upload_file
from app.services.retrieval_service import execute_retrieval_pipeline
from app.storage.object_store import get_object_storage
from app.structured_retrieval.sql_engine import ALLOWED_TEMPLATES, execute_structured_query
from app.workers.ingestion_worker import process_ingestion_job

api_router = APIRouter()
health_router = APIRouter()

_DEMO_CORPUS_PATH_CANDIDATES = [
    Path(__file__).resolve().parents[3] / "research" / "evaluation_datasets" / "benchmark_corpus.json",
    Path("/app/research/evaluation_datasets/benchmark_corpus.json"),
]


def _find_benchmark_corpus_path() -> Path | None:
    for p in _DEMO_CORPUS_PATH_CANDIDATES:
        if p.exists():
            return p
    return None


async def read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    """Read upload in 1 MB chunks, rejecting oversized payloads before buffering all memory."""
    total = 0
    parts: list[bytes] = []
    while True:
        block = await upload.read(1024 * 1024)
        if not block:
            break
        total += len(block)
        if total > max_bytes:
            raise ValidationAppError(
                f"Uploaded file exceeds limit of {max_bytes // (1024 * 1024)} MB.",
                code="file_too_large",
            )
        parts.append(block)
    return b"".join(parts)


def _sse_event(event_type: str, payload: dict[str, Any]) -> str:
    return "data: " + json.dumps({"type": event_type, **payload}, default=str) + "\n\n"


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


def _set_auth_cookie(response: Response, token: str) -> None:
    cfg = get_settings()
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=cfg.cookie_secure,
        samesite=cfg.cookie_samesite,
        max_age=cfg.access_token_expire_minutes * 60,
        path="/",
    )


# ---------------------------------------------------------------------------
# Health & Metrics
# ---------------------------------------------------------------------------


@health_router.get("/health/live", tags=["Health"])
async def health_live() -> dict[str, str]:
    return {"status": "alive"}


@health_router.get("/health/ready", tags=["Health"])
async def health_ready(response: Response) -> dict[str, Any]:
    cfg = get_settings()
    db_ok, db_msg = await check_db_health()
    emb_ok, emb_msg = True, f"{cfg.embedding_provider}:{cfg.embedding_model_name}"
    llm_ok, llm_msg = True, f"{cfg.llm_provider}:{cfg.llm_model_name}"
    try:
        get_embedding_provider(cfg)
    except Exception as exc:
        emb_ok, emb_msg = False, str(exc)
    try:
        get_llm_provider(cfg)
    except Exception as exc:
        llm_ok, llm_msg = False, str(exc)

    idx_stats = get_index_manager().stats()
    ready = db_ok and emb_ok and llm_ok
    if not ready:
        response.status_code = 503
    return {
        "status": "ready" if ready else "degraded",
        "database": {"ok": db_ok, "detail": db_msg},
        "embedding_provider": {"ok": emb_ok, "detail": emb_msg},
        "generation_provider": {"ok": llm_ok, "detail": llm_msg},
        "indexes": idx_stats,
        "optional_features": {
            "knowledge_graph": cfg.feature_knowledge_graph,
            "structured_sql_retrieval": cfg.feature_structured_sql_retrieval,
            "multimodal_ocr": cfg.feature_multimodal_ocr,
        },
    }


@health_router.get("/metrics", tags=["Monitoring"])
async def prometheus_metrics(request: Request) -> Response:
    cfg = get_settings()
    auth_header = request.headers.get("Authorization", "")
    if cfg.metrics_scrape_token and auth_header == f"Bearer {cfg.metrics_scrape_token}":
        body, content_type = render_prometheus_metrics()
        return Response(content=body, media_type=content_type)
    # Fallback: accept valid admin JWT
    token = auth_header[7:].strip() if auth_header.lower().startswith("bearer ") else request.cookies.get("access_token")
    if token:
        from app.security.auth import decode_access_token

        payload = decode_access_token(token)
        if payload.get("role") == RoleName.ADMIN.value:
            body, content_type = render_prometheus_metrics()
            return Response(content=body, media_type=content_type)
        raise AuthorizationError("Administrator role or metrics scrape token required.")
    raise AuthenticationError("Valid metrics scrape token or admin JWT required on /metrics.")


# ---------------------------------------------------------------------------
# Public Isolated Read-Only Investor Demonstration Endpoints
# ---------------------------------------------------------------------------


@api_router.get("/demo/overview", tags=["Public Demo"])
async def public_demo_overview() -> dict[str, Any]:
    """Return clearly labeled synthetic benchmark report & sample queries (zero private data)."""
    cfg = get_settings()
    if not cfg.enable_investor_demo:
        raise UnsupportedFeatureError("Public investor demo is disabled.")
    report_path = Path(__file__).resolve().parents[3] / "research" / "benchmarks" / "latest_benchmark_results.json"
    if not report_path.exists():
        report_path = Path("/app/research/benchmarks/latest_benchmark_results.json")
    benchmark = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else None

    corpus_path = _find_benchmark_corpus_path()
    sample_docs: list[dict[str, str]] = []
    if corpus_path:
        raw = json.loads(corpus_path.read_text(encoding="utf-8"))
        sample_docs = [{"doc_id": d["doc_id"], "title": d["title"]} for d in raw["documents"][:6]]

    return {
        "synthetic": True,
        "label": "Synthetic reference dataset for architecture demonstration only (zero private workspace data).",
        "sample_documents": sample_docs,
        "sample_queries": [
            "What is the maximum bearing temperature limit in the SOP and which alarm triggers after 120 seconds?",
            "How much cash and short-term equivalents did Apex Robotics hold at Q3 2026 quarter end?",
            "Compare bearing temperature limits between the current PUMP-104B SOP and the legacy 2024 manual",
            "ALM-309 cavitation alert mitigation procedure",
        ],
        "latest_benchmark": benchmark,
    }


@api_router.post("/demo/compare", tags=["Public Demo"])
async def public_demo_compare(payload: SearchRequest) -> dict[str, Any]:
    """Run live side-by-side Traditional vs Contextual Retrieval on the isolated synthetic corpus."""
    cfg = get_settings()
    if not cfg.enable_investor_demo:
        raise UnsupportedFeatureError("Public investor demo is disabled.")
    corpus_path = _find_benchmark_corpus_path()
    if not corpus_path:
        raise NotFoundError("Demo synthetic corpus is not available.")

    raw = json.loads(corpus_path.read_text(encoding="utf-8"))
    embedder = LocalHashedEmbeddingProvider()
    contextualizer = LocalExtractiveContextualizer()
    reranker = LocalCrossScorerReranker()
    idx_mgr = IndexManager()
    tenant_id = "public-demo-isolated"
    authorized_docs = {d["doc_id"] for d in raw["documents"]}
    chunk_meta: dict[str, dict[str, Any]] = {}

    for d in raw["documents"]:
        parsed = parse_document(filename=f"{d['doc_id']}.md", extension=".md", content=d["content"].encode("utf-8"), title=d["title"])
        drafts = chunk_document(
            parsed=parsed,
            document_id=d["doc_id"],
            document_version=1,
            tenant_id=tenant_id,
            source_id=d["doc_id"],
            strategy="structure_aware",
            chunk_size=380,
            chunk_overlap=48,
        )
        for i, ch in enumerate(drafts):
            neighbor = (drafts[i - 1].original_text[-400:] if i > 0 else "") + "\n" + (drafts[i + 1].original_text[:400] if i + 1 < len(drafts) else "")
            ctx_json, _, _ = await contextualizer.contextualize(
                document_title=ch.document_title,
                document_excerpt=parsed.full_text[:4000],
                section_heading=ch.section_heading,
                page_number=ch.page_number,
                chunk_text=ch.original_text,
                neighbor_context=neighbor,
            )
            ctx_text = build_contextualized_text(ctx_json.contextual_summary, ch.original_text)
            sv = embedder.embed_documents([ch.original_text])[0]
            cv = embedder.embed_documents([ctx_text])[0]
            idx_mgr.index_chunk(
                chunk_id=ch.chunk_id,
                tenant_id=tenant_id,
                document_id=d["doc_id"],
                original_text=ch.original_text,
                contextualized_text=ctx_text,
                model_version=embedder.model_name,
                standard_vector=sv,
                contextual_vector=cv,
            )
            chunk_meta[ch.chunk_id] = {
                "document_id": d["doc_id"],
                "title": d["title"],
                "section": ch.section_heading,
                "page_number": ch.page_number,
                "original_text": ch.original_text,
                "generated_context": ctx_json.contextual_summary,
                "contextualized_text": ctx_text,
            }

    pq = process_query(payload.query)
    trad = await run_hybrid_retrieval(
        processed_query=pq,
        tenant_id=tenant_id,
        authorized_doc_ids=authorized_docs,
        index_manager=idx_mgr,
        embedding_provider=embedder,
        top_k=min(payload.top_k, 5),
        mode="hybrid",
    )
    ctx = await run_hybrid_retrieval(
        processed_query=pq,
        tenant_id=tenant_id,
        authorized_doc_ids=authorized_docs,
        index_manager=idx_mgr,
        embedding_provider=embedder,
        top_k=min(payload.top_k, 8),
        mode="contextual_hybrid",
    )
    rr_inputs = [
        RerankInput(candidate=c, text=chunk_meta[c.chunk_id]["contextualized_text"], title=chunk_meta[c.chunk_id]["title"], section=chunk_meta[c.chunk_id]["section"])
        for c in ctx.candidates
    ]
    ctx_ranked, rr_ms, _ = await rerank_candidates(query=payload.query, inputs=rr_inputs, top_k=min(payload.top_k, 5), reranker=reranker, enable_mmr=True)

    def _serialize(cands: list) -> list[dict[str, Any]]:
        return [
            {
                "chunk_id": c.chunk_id,
                **{k: v for k, v in chunk_meta[c.chunk_id].items() if k != "contextualized_text"},
                "dense_rank": c.dense_rank,
                "dense_score": c.dense_score,
                "bm25_rank": c.bm25_rank,
                "bm25_score": c.bm25_score,
                "rrf_score": c.rrf_score,
                "rerank_score": c.rerank_score,
                "final_rank": c.final_rank,
                "matched_terms": c.matched_terms,
            }
            for c in cands
        ]

    return {
        "synthetic": True,
        "query": payload.query,
        "intent": pq.intent.value,
        "providers": {
            "embedding": embedder.model_name,
            "contextualizer": contextualizer.model_name,
            "reranker": reranker.model_name,
        },
        "traditional": {"mode": "hybrid", "stage_latencies_ms": trad.stage_latencies_ms, "results": _serialize(trad.candidates)},
        "contextual": {"mode": "contextual_hybrid+rerank", "stage_latencies_ms": {**ctx.stage_latencies_ms, "rerank_ms": rr_ms}, "results": _serialize(ctx_ranked)},
    }


# ---------------------------------------------------------------------------
# Authentication (Bearer JWT + HttpOnly Cookie)
# ---------------------------------------------------------------------------


@api_router.post("/auth/login", response_model=TokenResponse, tags=["Auth"])
async def login(payload: LoginRequest, response: Response, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    email = payload.email.strip().lower()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise AuthenticationError("Invalid email or password.", code="invalid_credentials")
    settings = get_settings()
    role_name = user.role.name if user.role else RoleName.VIEWER.value
    token = create_access_token(user_id=user.id, tenant_id=user.tenant_id, role=role_name, email=user.email)
    _set_auth_cookie(response, token)
    await set_tenant_context(db, user.tenant_id)
    await record_audit_event(db, tenant_id=user.tenant_id, actor_user_id=user.id, action="auth.login", resource_type="user", resource_id=user.id)
    await db.commit()
    return TokenResponse(
        access_token=token,
        expires_in_minutes=settings.access_token_expire_minutes,
        user=_to_user_summary(user),
    )


@api_router.post("/auth/logout", tags=["Auth"])
async def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(key="access_token", path="/")
    return {"logged_out": True}


@api_router.post("/auth/register", response_model=TokenResponse, status_code=201, tags=["Auth"])
async def register(payload: RegisterRequest, response: Response, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    settings = get_settings()
    if not settings.enable_public_registration:
        raise AuthorizationError("Public registration is disabled. Request an organization invitation.")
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
    _set_auth_cookie(response, token)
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
    visibility: str | None = Form(default=None),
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

    settings = get_settings()
    await set_tenant_context(db, user.tenant_id)
    eff_vis = visibility or settings.default_document_visibility
    if eff_vis not in ("tenant", "restricted", "private"):
        raise ValidationAppError("visibility must be tenant, restricted, or private.")

    raw = await read_upload_bounded(file, settings.max_upload_bytes)
    clean_name, ext = validate_upload_file(
        filename=file.filename or "document.txt",
        content=raw,
        allowed_extensions=settings.allowed_extensions_set,
        max_bytes=settings.max_upload_bytes,
    )
    content_hash = sha256_bytes(raw)
    idem_key = idempotency_key or f"{user.tenant_id}:{content_hash}:{clean_name}"

    # Return existing job safely if exact idempotency key already submitted by same tenant
    if idempotency_key:
        existing_job = (
            await db.execute(
                select(IngestionJob).where(
                    IngestionJob.tenant_id == user.tenant_id, IngestionJob.idempotency_key == idempotency_key
                )
            )
        ).scalar_one_or_none()
        if existing_job is not None:
            existing_doc = (
                await db.execute(select(Document).where(Document.id == existing_job.document_id))
            ).scalar_one_or_none()
            if existing_doc and await can_read_document(db, user, existing_doc):
                return {"document": _to_doc_summary(existing_doc), "job": _to_job_summary(existing_job)}

    # Duplicate check WITHOUT disclosing the other document's title or ID
    dup = (
        await db.execute(
            select(Document.id).where(
                Document.tenant_id == user.tenant_id,
                Document.content_hash == content_hash,
                Document.is_deleted.is_(False),
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictError("An identical document already exists in this workspace.")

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
        visibility=eff_vis,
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
        details={"filename": clean_name, "size": len(raw), "visibility": eff_vis},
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
    await set_tenant_context(db, user.tenant_id)
    auth_ids = await resolve_authorized_document_ids(db, user, ready_only=False)
    if not auth_ids:
        return DocumentListResponse(items=[], total=0, page=page, page_size=page_size)

    base = select(Document).where(Document.id.in_(auth_ids), Document.is_deleted.is_(False))
    if status:
        base = base.where(Document.status == status.upper())
    if domain_tag:
        base = base.where(Document.domain_tag == domain_tag)
    if search:
        like = f"%{search.strip()}%"
        base = base.where(Document.title.ilike(like) | Document.filename.ilike(like))

    total = int((await db.execute(select(func.count()).select_from(base.subquery()))).scalar() or 0)
    page_docs = (
        await db.execute(base.order_by(desc(Document.created_at)).offset((page - 1) * page_size).limit(page_size))
    ).scalars().all()
    return DocumentListResponse(items=[_to_doc_summary(d) for d in page_docs], total=total, page=page, page_size=page_size)


@api_router.get("/documents/{doc_id}", response_model=DocumentSummary, tags=["Documents"])
async def get_document(
    doc_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DocumentSummary:
    await set_tenant_context(db, user.tenant_id)
    doc = (await db.execute(select(Document).where(Document.id == doc_id, Document.is_deleted.is_(False)))).scalar_one_or_none()
    if doc is None or not await can_read_document(db, user, doc):
        PERMISSION_DENIALS_TOTAL.labels(resource_type="document").inc()
        raise NotFoundError("Document not found or access denied.")
    return _to_doc_summary(doc)


@api_router.get("/documents/{doc_id}/chunks", response_model=list[ChunkSummary], tags=["Documents"])
async def get_document_chunks(
    doc_id: str,
    version: int | None = Query(default=None, ge=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ChunkSummary]:
    await set_tenant_context(db, user.tenant_id)
    doc = (await db.execute(select(Document).where(Document.id == doc_id, Document.is_deleted.is_(False)))).scalar_one_or_none()
    if doc is None or not await can_read_document(db, user, doc):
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
            .offset((page - 1) * page_size)
            .limit(page_size)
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
    await set_tenant_context(db, user.tenant_id)
    doc = (await db.execute(select(Document).where(Document.id == doc_id, Document.is_deleted.is_(False)))).scalar_one_or_none()
    if doc is None or not await can_read_document(db, user, doc):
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
    await set_tenant_context(db, user.tenant_id)
    doc = (await db.execute(select(Document).where(Document.id == doc_id, Document.is_deleted.is_(False)))).scalar_one_or_none()
    if doc is None or doc.tenant_id != user.tenant_id:
        raise NotFoundError("Document not found.")
    if not await can_manage_document_permissions(db, user, doc):
        PERMISSION_DENIALS_TOTAL.labels(resource_type="document_permissions").inc()
        raise AuthorizationError("Only administrators, owners, or document admins may change permissions.")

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
    await set_tenant_context(db, user.tenant_id)
    doc = (await db.execute(select(Document).where(Document.id == doc_id, Document.is_deleted.is_(False)))).scalar_one_or_none()
    if doc is None or not await can_write_document(db, user, doc):
        PERMISSION_DENIALS_TOTAL.labels(resource_type="document_reindex").inc()
        raise AuthorizationError("Insufficient permissions to reindex this document.")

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
    await set_tenant_context(db, user.tenant_id)
    doc = (await db.execute(select(Document).where(Document.id == doc_id, Document.is_deleted.is_(False)))).scalar_one_or_none()
    if doc is None or doc.tenant_id != user.tenant_id:
        raise NotFoundError("Document not found.")
    if not await can_delete_document(db, user, doc):
        PERMISSION_DENIALS_TOTAL.labels(resource_type="document_delete").inc()
        raise AuthorizationError("Insufficient permissions to delete this document.")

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
    await set_tenant_context(db, user.tenant_id)
    auth_ids = await resolve_authorized_document_ids(db, user, ready_only=False)
    if not auth_ids:
        return []
    jobs = (
        await db.execute(
            select(IngestionJob)
            .where(IngestionJob.tenant_id == user.tenant_id, IngestionJob.document_id.in_(auth_ids))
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
    await set_tenant_context(db, user.tenant_id)
    job = (
        await db.execute(select(IngestionJob).where(IngestionJob.id == job_id, IngestionJob.tenant_id == user.tenant_id))
    ).scalar_one_or_none()
    if job is None or not await can_view_ingestion_job(db, user, job):
        PERMISSION_DENIALS_TOTAL.labels(resource_type="ingestion_job").inc()
        raise NotFoundError("Ingestion job not found or access denied.")
    return _to_job_summary(job)


@api_router.post("/jobs/{job_id}/cancel", response_model=JobSummary, tags=["Jobs"])
async def cancel_job(
    job_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JobSummary:
    await set_tenant_context(db, user.tenant_id)
    job = (
        await db.execute(select(IngestionJob).where(IngestionJob.id == job_id, IngestionJob.tenant_id == user.tenant_id))
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("Ingestion job not found.")
    if not await can_cancel_ingestion_job(db, user, job):
        PERMISSION_DENIALS_TOTAL.labels(resource_type="ingestion_job_cancel").inc()
        raise AuthorizationError("Insufficient permissions to cancel this ingestion job.")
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
    await set_tenant_context(db, user.tenant_id)
    auth_ids = await resolve_authorized_document_ids(db, user, ready_only=False)
    if not auth_ids:
        return []
    rows = (
        await db.execute(
            select(IngestionFailure)
            .where(IngestionFailure.tenant_id == user.tenant_id, IngestionFailure.document_id.in_(auth_ids))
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
# Search, Query & Honest Real-Stage SSE Streaming (zero artificial sleeps!)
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


async def _prepare_conversation(
    db: AsyncSession, user: User, payload: QueryRequest
) -> tuple[Conversation, list[dict[str, str]], list[str]]:
    await set_tenant_context(db, user.tenant_id)
    history_turns: list[dict[str, str]] = []
    history_user_texts: list[str] = []
    if payload.conversation_id:
        conv = (
            await db.execute(select(Conversation).where(Conversation.id == payload.conversation_id))
        ).scalar_one_or_none()
        if conv is None or not await can_view_conversation(user, conv):
            raise NotFoundError("Conversation not found.")
        prev_msgs = (
            await db.execute(
                select(Message).where(Message.conversation_id == conv.id).order_by(desc(Message.created_at)).limit(8)
            )
        ).scalars().all()
        for m in reversed(prev_msgs):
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
    db.add(Message(conversation_id=conv.id, tenant_id=user.tenant_id, role="user", content=payload.query))
    await db.flush()
    return conv, history_turns, history_user_texts


async def _persist_answer(
    db: AsyncSession,
    user: User,
    conv: Conversation,
    payload: QueryRequest,
    ret: Any,
    gen: Any,
    total_ms: float,
) -> QueryResponse:
    if gen.rejected_citations:
        CITATION_FAILURES_TOTAL.inc(len(gen.rejected_citations))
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
        model_version=f"{gen.provider_name}:{gen.model_version}",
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
        model_version=f"{gen.provider_name}:{gen.model_version}",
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
    t0 = time.perf_counter()
    conv, history_turns, history_user_texts = await _prepare_conversation(db, user, payload)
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
    total_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return await _persist_answer(db, user, conv, payload, ret, gen, total_ms)


@api_router.post("/query/stream", tags=["Retrieval"])
async def grounded_query_stream(
    payload: QueryRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Honest real-stage SSE streaming with zero artificial delays."""

    async def event_generator() -> AsyncGenerator[str, None]:
        t0 = time.perf_counter()
        try:
            yield _sse_event("stage", {"stage": "understanding_query", "label": "Understanding query"})
            conv, history_turns, history_user_texts = await _prepare_conversation(db, user, payload)

            yield _sse_event("stage", {"stage": "retrieving", "label": "Finding authorized evidence"})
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

            yield _sse_event(
                "meta",
                {
                    "conversation_id": conv.id,
                    "intent": ret.processed_query.intent.value,
                    "authorized_documents": ret.total_authorized_documents,
                    "candidate_count": len(ret.sources),
                },
            )
            yield _sse_event("stage", {"stage": "generating", "label": "Synthesizing grounded answer"})
            gen = await generate_grounded_answer(
                query=ret.processed_query.effective_query,
                intent=ret.processed_query.intent,
                sources=ret.sources,
                conversation_history=history_turns,
            )

            yield _sse_event("stage", {"stage": "validating_citations", "label": "Validating verbatim citations"})
            total_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            result = await _persist_answer(db, user, conv, payload, ret, gen, total_ms)
            yield _sse_event("final", {"payload": result.model_dump()})
        except Exception as exc:
            await db.rollback()
            yield _sse_event("error", {"error": str(exc)})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# Conversations (with Historical Citation Re-Authorization & Redaction!)
# ---------------------------------------------------------------------------


@api_router.get("/conversations", tags=["Conversations"])
async def list_conversations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    await set_tenant_context(db, user.tenant_id)
    convs = (
        await db.execute(
            select(Conversation)
            .where(Conversation.tenant_id == user.tenant_id, Conversation.user_id == user.id)
            .order_by(desc(Conversation.updated_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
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
    await set_tenant_context(db, user.tenant_id)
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
    await set_tenant_context(db, user.tenant_id)
    conv = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one_or_none()
    if conv is None or not await can_view_conversation(user, conv):
        raise NotFoundError("Conversation not found.")

    msgs = (
        await db.execute(select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at))
    ).scalars().all()
    msg_ids = [m.id for m in msgs]
    cits_by_msg: dict[str, list[Citation]] = {}
    if msg_ids:
        all_cits = (await db.execute(select(Citation).where(Citation.message_id.in_(msg_ids)))).scalars().all()
        for c in all_cits:
            cits_by_msg.setdefault(c.message_id, []).append(c)

    # Re-authorize every historical citation against CURRENT permissions & active documents
    auth_doc_ids = set(await resolve_authorized_document_ids(db, user, ready_only=True))

    msg_list = []
    for m in msgs:
        safe_content, safe_cits, was_redacted = await filter_and_redact_historical_message(
            authorized_doc_ids=auth_doc_ids,
            content=m.content,
            citations=cits_by_msg.get(m.id, []),
            role=m.role,
        )
        msg_list.append(
            {
                "id": m.id,
                "role": m.role,
                "content": safe_content,
                "evidence_status": "INSUFFICIENT_EVIDENCE" if was_redacted else m.evidence_status,
                "redacted": was_redacted,
                "conflicting_evidence": [] if was_redacted else (m.conflicting_evidence_json or []),
                "limitations": (
                    ["Historical answer redacted because a cited document is revoked or deleted."]
                    if was_redacted
                    else (m.limitations_json or [])
                ),
                "retrieval_run_id": m.retrieval_run_id,
                "latency_ms": m.latency_ms,
                "citations": safe_cits,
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
    await set_tenant_context(db, user.tenant_id)
    if not await can_submit_feedback(
        db, user, message_id=payload.message_id, retrieval_run_id=payload.retrieval_run_id
    ):
        PERMISSION_DENIALS_TOTAL.labels(resource_type="feedback").inc()
        raise AuthorizationError("Cannot submit feedback on an unauthorized message or retrieval run.")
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
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    await set_tenant_context(db, user.tenant_id)
    stmt = select(Feedback).where(Feedback.tenant_id == user.tenant_id)
    if not (user.role and user.role.name == RoleName.ADMIN.value):
        stmt = stmt.where(Feedback.user_id == user.id)
    rows = (
        await db.execute(stmt.order_by(desc(Feedback.created_at)).offset((page - 1) * page_size).limit(page_size))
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
    await set_tenant_context(db, user.tenant_id)
    corpus_path = _find_benchmark_corpus_path()
    if corpus_path is None:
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
    await set_tenant_context(db, user.tenant_id)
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
    await set_tenant_context(db, user.tenant_id)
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
    await set_tenant_context(db, user.tenant_id)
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
    await set_tenant_context(db, user.tenant_id)
    return await execute_structured_query(
        db,
        tenant_id=user.tenant_id,
        template=payload.template,
        asset_code=payload.asset_code,
        priority=payload.priority,
        limit=payload.limit,
    )


# ---------------------------------------------------------------------------
# Dashboard (SQL Aggregates, Scoped Stats) & Admin Registries
# ---------------------------------------------------------------------------


@api_router.get("/dashboard/summary", tags=["Dashboard"])
async def dashboard_summary(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    settings = get_settings()
    await set_tenant_context(db, user.tenant_id)
    auth_ids = await resolve_authorized_document_ids(db, user, ready_only=False)
    ready_count = 0
    chunk_total = 0
    job_count = 0
    if auth_ids:
        agg = (
            await db.execute(
                select(
                    func.count(Document.id),
                    func.coalesce(func.sum(Document.chunk_count), 0),
                ).where(
                    Document.id.in_(auth_ids),
                    Document.is_deleted.is_(False),
                    Document.status == DocumentStatus.READY.value,
                )
            )
        ).one()
        ready_count = int(agg[0] or 0)
        chunk_total = int(agg[1] or 0)
        job_count = int(
            (await db.execute(select(func.count(IngestionJob.id)).where(IngestionJob.tenant_id == user.tenant_id, IngestionJob.document_id.in_(auth_ids)))).scalar() or 0
        )

    conv_count = int(
        (await db.execute(select(func.count(Conversation.id)).where(Conversation.tenant_id == user.tenant_id, Conversation.user_id == user.id))).scalar() or 0
    )
    eval_count = int(
        (await db.execute(select(func.count(EvaluationRun.id)).where(EvaluationRun.tenant_id == user.tenant_id))).scalar() or 0
    )
    fb_count = int(
        (await db.execute(select(func.count(Feedback.id)).where(Feedback.tenant_id == user.tenant_id, Feedback.user_id == user.id))).scalar() or 0
    )

    is_admin_user = bool(user.role and user.role.name == RoleName.ADMIN.value)
    cache_stats = (
        get_cache(settings.cache_backend, settings.redis_url, settings.cache_default_ttl_seconds).stats()
        if is_admin_user
        else {"backend": settings.cache_backend, "hit_rate": 0.0, "hits": 0, "misses": 0, "scoped": True}
    )
    indexes = get_index_manager().stats() if is_admin_user else {"authorized_chunks": chunk_total}

    return {
        "authorized_documents": len(auth_ids),
        "ready_documents": ready_count,
        "indexed_chunks": chunk_total,
        "conversations": conv_count,
        "evaluation_runs": eval_count,
        "feedback_items": fb_count,
        "ingestion_jobs": job_count,
        "cache": cache_stats,
        "indexes": indexes,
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
    await set_tenant_context(db, admin.tenant_id)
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
