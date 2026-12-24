"""Idempotent database seeding for roles, demo users, registries, sample docs, and industrial data."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import Settings, get_settings
from app.core.hashing import sha256_bytes
from app.core.logging import get_logger
from app.models.entities import (
    Document,
    DocumentStatus,
    DocumentVersion,
    EvaluationDataset,
    IndustrialAlarmEvent,
    IndustrialAsset,
    IngestionJob,
    MaintenanceRecord,
    ModelVersion,
    Organization,
    Permission,
    PromptVersion,
    Role,
    RoleName,
    RolePermission,
    Tenant,
    User,
)
from app.security.auth import hash_password
from app.storage.object_store import get_object_storage
from app.workers.ingestion_worker import process_ingestion_job

logger = get_logger(__name__)

_ROLE_DEFS = [
    (RoleName.ADMIN.value, "Full platform administrator with access to registries, audits, and user management."),
    (RoleName.EDITOR.value, "Can upload, reindex, delete, and manage document permissions."),
    (RoleName.ANALYST.value, "Can upload documents, search, query, evaluate, and submit feedback."),
    (RoleName.VIEWER.value, "Read-only access to authorized documents, search, and chat."),
]

_PERM_CODES = [
    ("docs:read", "Read authorized documents"),
    ("docs:write", "Upload and update documents"),
    ("docs:delete", "Delete documents"),
    ("docs:manage_permissions", "Manage document ACLs"),
    ("query:execute", "Run hybrid search and grounded queries"),
    ("eval:run", "Execute retrieval evaluation benchmarks"),
    ("admin:access", "View admin settings, registries, and audit logs"),
]


async def seed_database(db: AsyncSession, settings: Settings | None = None) -> None:
    cfg = settings or get_settings()

    # 1. Roles & permissions
    roles_by_name: dict[str, Role] = {}
    for rname, desc in _ROLE_DEFS:
        role = (await db.execute(select(Role).where(Role.name == rname))).scalar_one_or_none()
        if role is None:
            role = Role(name=rname, description=desc)
            db.add(role)
            await db.flush()
        roles_by_name[rname] = role

    perms_by_code: dict[str, Permission] = {}
    for code, desc in _PERM_CODES:
        perm = (await db.execute(select(Permission).where(Permission.code == code))).scalar_one_or_none()
        if perm is None:
            perm = Permission(code=code, description=desc)
            db.add(perm)
            await db.flush()
        perms_by_code[code] = perm

    role_grants = {
        RoleName.ADMIN.value: list(perms_by_code.keys()),
        RoleName.EDITOR.value: ["docs:read", "docs:write", "docs:delete", "docs:manage_permissions", "query:execute", "eval:run"],
        RoleName.ANALYST.value: ["docs:read", "docs:write", "query:execute", "eval:run"],
        RoleName.VIEWER.value: ["docs:read", "query:execute"],
    }
    for rname, codes in role_grants.items():
        role = roles_by_name[rname]
        for code in codes:
            perm = perms_by_code[code]
            exists = (
                await db.execute(
                    select(RolePermission).where(RolePermission.role_id == role.id, RolePermission.permission_id == perm.id)
                )
            ).scalar_one_or_none()
            if exists is None:
                db.add(RolePermission(role_id=role.id, permission_id=perm.id))

    # 2. Organization & Default Tenant
    org = (await db.execute(select(Organization).where(Organization.slug == "default-org"))).scalar_one_or_none()
    if org is None:
        org = Organization(name="Contextual Research Organization", slug="default-org")
        db.add(org)
        await db.flush()

    tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default-tenant"))).scalar_one_or_none()
    if tenant is None:
        tenant = Tenant(
            organization_id=org.id,
            name="Primary Workspace",
            slug="default-tenant",
            settings_json={"domain_mode": "general"},
        )
        db.add(tenant)
        await db.flush()

    # 3. Model & Prompt Registries
    if not (await db.execute(select(ModelVersion))).scalars().first():
        db.add_all([
            ModelVersion(component="embedding", provider=cfg.embedding_provider, model_name=cfg.embedding_model_name, version_tag="v1.0", config_json={"dimension": cfg.embedding_dimension}, is_active=True),
            ModelVersion(component="contextualizer", provider=cfg.contextualizer_provider, model_name=cfg.contextualizer_model_name, version_tag="v1.0", config_json={"max_context_chars": cfg.contextualizer_max_context_chars}, is_active=True),
            ModelVersion(component="reranker", provider=cfg.reranker_provider, model_name=cfg.reranker_model_name, version_tag="v1.0", config_json={"top_n": cfg.reranker_top_n}, is_active=True),
            ModelVersion(component="llm", provider=cfg.llm_provider, model_name=cfg.llm_model_name, version_tag="v1.0", config_json={"temperature": cfg.llm_temperature}, is_active=True),
        ])
    if not (await db.execute(select(PromptVersion))).scalars().first():
        from app.contextualization.engine import CONTEXTUALIZATION_SYSTEM_PROMPT
        from app.generation.engine import GENERATION_SYSTEM_PROMPT

        db.add_all([
            PromptVersion(name="contextual_enrichment", version_tag=cfg.contextualizer_prompt_version, purpose="contextualization", template_text=CONTEXTUALIZATION_SYSTEM_PROMPT, is_active=True),
            PromptVersion(name="grounded_generation", version_tag=cfg.llm_prompt_version, purpose="generation", template_text=GENERATION_SYSTEM_PROMPT, is_active=True),
        ])

    await db.commit()

    if not cfg.enable_demo_seed:
        return

    # 4. Demo Users (only seeded when enabled via env flag)
    admin = (await db.execute(select(User).where(User.email == cfg.demo_admin_email))).scalar_one_or_none()
    if admin is None:
        admin = User(
            tenant_id=tenant.id,
            role_id=roles_by_name[RoleName.ADMIN.value].id,
            email=cfg.demo_admin_email,
            full_name="Platform Administrator",
            password_hash=hash_password(cfg.demo_admin_password),
            is_active=True,
        )
        db.add(admin)
        await db.flush()

    analyst = (await db.execute(select(User).where(User.email == cfg.demo_user_email))).scalar_one_or_none()
    if analyst is None:
        analyst = User(
            tenant_id=tenant.id,
            role_id=roles_by_name[RoleName.ANALYST.value].id,
            email=cfg.demo_user_email,
            full_name="Research Analyst",
            password_hash=hash_password(cfg.demo_user_password),
            is_active=True,
        )
        db.add(analyst)
        await db.flush()

    # 5. Industrial sample structured records (clearly labeled synthetic demo data)
    if cfg.feature_industrial_module and not (await db.execute(select(IndustrialAsset).where(IndustrialAsset.tenant_id == tenant.id))).scalars().first():
        db.add_all([
            IndustrialAsset(tenant_id=tenant.id, asset_code="PLANT-N", name="Plant North", asset_type="site", location="Zone A", criticality="high"),
            IndustrialAsset(tenant_id=tenant.id, asset_code="PUMP-104B", name="Primary Cooling Pump", asset_type="pump", parent_asset_code="PLANT-N", location="Bay 3", criticality="critical"),
            IndustrialAsset(tenant_id=tenant.id, asset_code="VLV-210", name="Suction Isolation Valve", asset_type="valve", parent_asset_code="PUMP-104B", location="Bay 3", criticality="high"),
            IndustrialAsset(tenant_id=tenant.id, asset_code="TRB-202", name="Auxiliary Steam Turbine", asset_type="turbine", parent_asset_code="PLANT-N", location="Hall B", criticality="critical"),
        ])
        now = datetime.now(UTC)
        db.add_all([
            IndustrialAlarmEvent(tenant_id=tenant.id, asset_code="PUMP-104B", alarm_code="ALM-301", alarm_type="HIGH_TEMP", priority="critical", message="Bearing temperature exceeded 85C threshold", is_chattering=False, occurred_at=now - timedelta(hours=18)),
            IndustrialAlarmEvent(tenant_id=tenant.id, asset_code="PUMP-104B", alarm_code="ALM-309", alarm_type="CAVITATION", priority="high", message="Cavitation alert triggered after VLV-210 closure", is_chattering=False, occurred_at=now - timedelta(hours=12)),
            IndustrialAlarmEvent(tenant_id=tenant.id, asset_code="TRB-202", alarm_code="ALM-512", alarm_type="VIBRATION", priority="high", message="Chattering vibration alarm on seal housing", is_chattering=True, occurred_at=now - timedelta(hours=6)),
            IndustrialAlarmEvent(tenant_id=tenant.id, asset_code="TRB-202", alarm_code="ALM-512", alarm_type="VIBRATION", priority="high", message="Chattering vibration alarm repeated", is_chattering=True, occurred_at=now - timedelta(hours=5, minutes=40)),
            IndustrialAlarmEvent(tenant_id=tenant.id, asset_code="VLV-210", alarm_code="ALM-115", alarm_type="POSITION", priority="medium", message="Valve feedback drift detected", is_chattering=False, occurred_at=now - timedelta(hours=2)),
        ])
        db.add_all([
            MaintenanceRecord(tenant_id=tenant.id, asset_code="TRB-202", work_order_id="WO-4490", action_type="preventive", summary="Mandated lubrication oil sampling every 30 days following INC-8841.", performed_at=now - timedelta(days=5)),
            MaintenanceRecord(tenant_id=tenant.id, asset_code="PUMP-104B", work_order_id="SEAL-902", action_type="corrective", summary="Scheduled mechanical seal inspection and axial vibration baseline.", performed_at=now - timedelta(days=2)),
        ])

    # 6. Load curated benchmark dataset & seed sample documents for immediate exploration
    corpus_path = Path(__file__).resolve().parents[3] / "research" / "evaluation_datasets" / "benchmark_corpus.json"
    if not corpus_path.exists():
        # Docker container fallback path
        alt = Path("/app/research/evaluation_datasets/benchmark_corpus.json")
        if alt.exists():
            corpus_path = alt

    if corpus_path.exists():
        data = json.loads(corpus_path.read_text(encoding="utf-8"))
        existing_ds = (
            await db.execute(select(EvaluationDataset).where(EvaluationDataset.tenant_id == tenant.id, EvaluationDataset.name == data["dataset_name"]))
        ).scalar_one_or_none()
        if existing_ds is None:
            db.add(
                EvaluationDataset(
                    tenant_id=tenant.id,
                    name=data["dataset_name"],
                    version=data.get("version", "1.0.0"),
                    description=data.get("description", ""),
                    split=data.get("split", "test"),
                    items_json=data["queries"],
                )
            )

        existing_docs = (await db.execute(select(Document).where(Document.tenant_id == tenant.id))).scalars().first()
        if existing_docs is None:
            storage = get_object_storage(cfg)
            jobs_to_run: list[str] = []
            for raw_doc in data["documents"]:
                payload = raw_doc["content"].encode("utf-8")
                c_hash = sha256_bytes(payload)
                storage_key = f"{tenant.id}/{raw_doc['doc_id']}/v1/{raw_doc['doc_id']}.md"
                storage.put(storage_key, payload, content_type="text/markdown")
                doc = Document(
                    id=raw_doc["doc_id"],
                    tenant_id=tenant.id,
                    owner_id=admin.id,
                    source_id=raw_doc["doc_id"],
                    title=raw_doc["title"],
                    filename=f"{raw_doc['doc_id']}.md",
                    mime_type="text/markdown",
                    file_extension=".md",
                    file_size_bytes=len(payload),
                    content_hash=c_hash,
                    storage_key=storage_key,
                    domain_tag="reference_benchmark",
                    visibility="tenant",
                    status=DocumentStatus.UPLOADED.value,
                    latest_version=1,
                    active_version=0,
                )
                db.add(doc)
                await db.flush()
                ver = DocumentVersion(
                    document_id=doc.id,
                    tenant_id=tenant.id,
                    version_number=1,
                    content_hash=c_hash,
                    storage_key=storage_key,
                    status=DocumentStatus.UPLOADED.value,
                    chunking_strategy=cfg.chunking_default_strategy,
                    chunk_size=380,
                    chunk_overlap=48,
                )
                db.add(ver)
                await db.flush()
                job = IngestionJob(
                    tenant_id=tenant.id,
                    document_id=doc.id,
                    document_version_id=ver.id,
                    idempotency_key=f"seed:{doc.id}:v1",
                    status=DocumentStatus.UPLOADED.value,
                )
                db.add(job)
                await db.flush()
                jobs_to_run.append(job.id)
            await db.commit()
            for jid in jobs_to_run:
                await process_ingestion_job(jid, cfg)
            logger.info("Seeded %d reference documents into active index.", len(jobs_to_run))
            return

    await db.commit()
