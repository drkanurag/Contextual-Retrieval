"""Integration, API, security, cross-tenant leakage, deletion & permission-revocation tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.config.settings import Settings
from app.core.cache import reset_cache
from app.core.database import dispose_engine, get_session_factory
from app.indexing.manager import get_index_manager
from app.main import create_app
from app.models.entities import Organization, Role, RoleName, Tenant, User
from app.security.auth import hash_password
from app.storage.object_store import reset_object_storage


@pytest.fixture
async def test_client(tmp_path: Path):
    reset_cache()
    reset_object_storage()
    get_index_manager().clear()

    db_path = tmp_path / "test.db"
    storage_dir = tmp_path / "store"
    settings = Settings(
        app_env="test",
        secret_key="test-secret-key-super-safe-for-unit-tests-123456",
        database_url=f"sqlite+aiosqlite:///{db_path.as_posix()}",
        storage_local_path=str(storage_dir),
        enable_demo_seed=True,
        demo_admin_email="admin@test.local",
        demo_admin_password="AdminPassword!123",
        demo_user_email="analyst@test.local",
        demo_user_password="UserPassword!123",
        rate_limit_requests_per_minute=5000,
    )
    app = create_app(settings_override=settings)
    async with app.router.lifespan_context(app):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client, settings
    await dispose_engine()


async def _login(client: AsyncClient, email: str, password: str) -> str:
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.integration
async def test_health_auth_security_headers_and_rbac(test_client):
    client, settings = test_client
    r_live = await client.get("/health/live")
    assert r_live.status_code == 200
    assert r_live.headers["X-Content-Type-Options"] == "nosniff"
    assert "X-Correlation-ID" in r_live.headers

    r_ready = await client.get("/health/ready")
    assert r_ready.status_code == 200
    assert r_ready.json()["database"]["ok"] is True

    # Unauthenticated access rejected
    assert (await client.get("/api/v1/documents")).status_code == 401
    assert (await client.get("/metrics")).status_code == 401

    analyst_tok = await _login(client, settings.demo_user_email, settings.demo_user_password)
    # Analyst cannot access admin overview or Prometheus metrics
    assert (await client.get("/api/v1/admin/overview", headers={"Authorization": f"Bearer {analyst_tok}"})).status_code == 403
    assert (await client.get("/metrics", headers={"Authorization": f"Bearer {analyst_tok}"})).status_code == 403

    admin_tok = await _login(client, settings.demo_admin_email, settings.demo_admin_password)
    assert (await client.get("/api/v1/admin/overview", headers={"Authorization": f"Bearer {admin_tok}"})).status_code == 200
    assert (await client.get("/metrics", headers={"Authorization": f"Bearer {admin_tok}"})).status_code == 200


@pytest.mark.integration
async def test_full_document_lifecycle_search_query_permission_and_delete(test_client):
    client, settings = test_client
    admin_tok = await _login(client, settings.demo_admin_email, settings.demo_admin_password)
    analyst_tok = await _login(client, settings.demo_user_email, settings.demo_user_password)
    admin_h = {"Authorization": f"Bearer {admin_tok}"}
    analyst_h = {"Authorization": f"Bearer {analyst_tok}"}

    # 1. Upload a restricted document owned by admin
    doc_text = (
        b"# Alpha Vault Secret Protocol\n\n"
        b"## Token Policy\n"
        b"Project ZETA-771 requires dual hardware tokens rotated every 14 days.\n"
    )
    up = await client.post(
        "/api/v1/documents/upload",
        headers=admin_h,
        files={"file": ("zeta_protocol.md", doc_text, "text/markdown")},
        data={"title": "Alpha Vault Secret Protocol", "visibility": "tenant", "sync": "true"},
    )
    assert up.status_code == 202, up.text
    doc_id = up.json()["document"]["id"]
    assert up.json()["document"]["status"] == "READY"
    assert up.json()["job"]["status"] == "READY"

    # 2. Analyst can retrieve it while visibility == tenant (populates cache)
    s1 = await client.post("/api/v1/search", headers=analyst_h, json={"query": "ZETA-771 hardware tokens", "top_k": 5})
    assert s1.status_code == 200
    assert any(r["document_id"] == doc_id for r in s1.json()["results"])

    # 3. Admin restricts document to private -> analyst MUST NOT receive cached or live evidence
    perm = await client.put(
        f"/api/v1/documents/{doc_id}/permissions",
        headers=admin_h,
        json={"visibility": "private", "grants": []},
    )
    assert perm.status_code == 200
    s2 = await client.post("/api/v1/search", headers=analyst_h, json={"query": "ZETA-771 hardware tokens", "top_k": 5})
    assert s2.status_code == 200
    assert not any(r["document_id"] == doc_id for r in s2.json()["results"])
    assert (await client.get(f"/api/v1/documents/{doc_id}", headers=analyst_h)).status_code == 404

    # 4. Admin runs grounded query & SSE stream
    q = await client.post("/api/v1/query", headers=admin_h, json={"query": "What does ZETA-771 require?", "top_k": 5})
    assert q.status_code == 200
    q_data = q.json()
    assert q_data["evidence_status"] in ("SUPPORTED", "PARTIALLY_SUPPORTED")
    assert len(q_data["citations"]) >= 1
    assert all(c["verified"] is True for c in q_data["citations"])

    stream = await client.post("/api/v1/query/stream", headers=admin_h, json={"query": "ZETA-771 rotation", "top_k": 3})
    assert stream.status_code == 200
    events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
    assert any(ev["type"] == "token" for ev in events)
    assert any(ev["type"] == "final" for ev in events)

    # 5. Unanswerable question abstains explicitly
    u = await client.post(
        "/api/v1/query",
        headers=admin_h,
        json={"query": "What was the winning lottery number in Mars colony Ares-99?", "top_k": 5},
    )
    assert u.status_code == 200
    assert u.json()["evidence_status"] == "INSUFFICIENT_EVIDENCE"

    # 6. Delete document -> must vanish from retrieval
    d = await client.delete(f"/api/v1/documents/{doc_id}", headers=admin_h)
    assert d.status_code == 200
    s3 = await client.post("/api/v1/search", headers=admin_h, json={"query": "ZETA-771 hardware tokens", "top_k": 5})
    assert not any(r["document_id"] == doc_id for r in s3.json()["results"])


@pytest.mark.security
async def test_cross_tenant_isolation(test_client):
    client, settings = test_client
    admin_tok = await _login(client, settings.demo_admin_email, settings.demo_admin_password)

    # Provision a second isolated tenant & user directly in DB
    factory = get_session_factory()
    async with factory() as db:
        org = (await db.execute(select(Organization))).scalars().first()
        role = (await db.execute(select(Role).where(Role.name == RoleName.ADMIN.value))).scalar_one()
        t2 = Tenant(organization_id=org.id, name="Other Tenant", slug="other-tenant")
        db.add(t2)
        await db.flush()
        u2 = User(
            tenant_id=t2.id,
            role_id=role.id,
            email="other@tenant2.local",
            full_name="Tenant Two Admin",
            password_hash=hash_password("TenantTwo!Pass9"),
            is_active=True,
        )
        db.add(u2)
        await db.commit()

    t2_tok = await _login(client, "other@tenant2.local", "TenantTwo!Pass9")

    # Tenant 2 must see zero documents from default tenant
    docs_t2 = await client.get("/api/v1/documents", headers={"Authorization": f"Bearer {t2_tok}"})
    assert docs_t2.status_code == 200
    assert docs_t2.json()["total"] == 0

    search_t2 = await client.post(
        "/api/v1/search",
        headers={"Authorization": f"Bearer {t2_tok}"},
        json={"query": "PUMP-104B bearing temperature", "top_k": 10},
    )
    assert search_t2.status_code == 200
    assert search_t2.json()["results"] == []

    # Tenant 1 still sees its seeded reference corpus
    docs_t1 = await client.get("/api/v1/documents", headers={"Authorization": f"Bearer {admin_tok}"})
    assert docs_t1.json()["total"] >= 1


@pytest.mark.integration
async def test_knowledge_graph_structured_sql_and_evaluations(test_client):
    client, settings = test_client
    admin_tok = await _login(client, settings.demo_admin_email, settings.demo_admin_password)
    headers = {"Authorization": f"Bearer {admin_tok}"}

    kg = await client.get("/api/v1/knowledge-graph", headers=headers)
    assert kg.status_code == 200
    assert len(kg.json()["nodes"]) >= 1

    sq = await client.post("/api/v1/structured/query", headers=headers, json={"template": "alarm_summary_by_priority"})
    assert sq.status_code == 200
    assert sq.json()["method"] == "deterministic_sql"
    assert sq.json()["total_alarms"] >= 1

    # Disallowed template rejected
    bad = await client.post("/api/v1/structured/query", headers=headers, json={"template": "DROP TABLE users"})
    assert bad.status_code == 422

    # Run real ablation evaluation A-G
    ev = await client.post("/api/v1/evaluations", headers=headers, json={"name": "CI Ablation Check", "top_k": 5})
    assert ev.status_code == 201, ev.text
    exps = ev.json()["report"]["experiments"]
    assert [e["code"] for e in exps] == ["A", "B", "C", "D", "E", "F", "G"]
    assert all(0.0 <= e["mrr"] <= 1.0 for e in exps)
