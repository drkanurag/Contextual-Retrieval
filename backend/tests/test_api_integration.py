"""Integration, API, security, historical redaction, real-stage SSE, and public demo tests."""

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
        enable_investor_demo=True,
        enable_public_registration=False,
        default_document_visibility="private",
        demo_admin_email="admin@test.local",
        demo_admin_password="AdminPassword!123",
        demo_user_email="analyst@test.local",
        demo_user_password="UserPassword!123",
        rate_limit_requests_per_minute=5000,
        auth_rate_limit_per_minute=1000,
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
async def test_health_auth_public_demo_and_registration_disabled(test_client):
    client, settings = test_client
    r_live = await client.get("/health/live")
    assert r_live.status_code == 200
    assert r_live.headers["X-Content-Type-Options"] == "nosniff"

    r_ready = await client.get("/health/ready")
    assert r_ready.status_code == 200
    body = r_ready.json()
    assert body["database"] == {"ok": True, "detail": "ok"}
    assert body["embedding_provider"] == {"ok": True, "detail": "ok"}
    assert body["generation_provider"] == {"ok": True, "detail": "ok"}
    assert "indexes" not in body

    # Public investor demo works without login and labels synthetic data
    demo = await client.get("/api/v1/demo/overview")
    assert demo.status_code == 200
    assert demo.json()["synthetic"] is True

    cmp_res = await client.post("/api/v1/demo/compare", json={"query": "ALM-309 cavitation alert", "top_k": 3})
    assert cmp_res.status_code == 200
    assert cmp_res.json()["synthetic"] is True
    assert len(cmp_res.json()["contextual"]["results"]) >= 1

    # Public registration disabled by default
    reg = await client.post("/api/v1/auth/register", json={"email": "new@x.com", "full_name": "New", "password": "StrongPassword!123"})
    assert reg.status_code == 403

    # RBAC on admin & metrics
    analyst_tok = await _login(client, settings.demo_user_email, settings.demo_user_password)
    assert (await client.get("/api/v1/admin/overview", headers={"Authorization": f"Bearer {analyst_tok}"})).status_code == 403
    assert (await client.get("/metrics", headers={"Authorization": f"Bearer {analyst_tok}"})).status_code == 403

    admin_tok = await _login(client, settings.demo_admin_email, settings.demo_admin_password)
    assert (await client.get("/api/v1/admin/overview", headers={"Authorization": f"Bearer {admin_tok}"})).status_code == 200
    assert (await client.get("/metrics", headers={"Authorization": f"Bearer {admin_tok}"})).status_code == 200


@pytest.mark.security
async def test_permission_revocation_historical_redaction_job_auth_and_duplicate_nondisclosure(test_client):
    client, settings = test_client
    admin_tok = await _login(client, settings.demo_admin_email, settings.demo_admin_password)
    analyst_tok = await _login(client, settings.demo_user_email, settings.demo_user_password)
    admin_h = {"Authorization": f"Bearer {admin_tok}"}
    analyst_h = {"Authorization": f"Bearer {analyst_tok}"}

    # 1. Admin uploads doc with visibility=tenant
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
    job_id = up.json()["job"]["id"]

    # 2. Duplicate upload must NOT disclose existing doc ID or title
    dup = await client.post(
        "/api/v1/documents/upload",
        headers=analyst_h,
        files={"file": ("copy.md", doc_text, "text/markdown")},
        data={"title": "Copy", "visibility": "private", "sync": "true"},
    )
    assert dup.status_code == 409
    assert doc_id not in dup.text
    assert "Alpha Vault Secret Protocol" not in dup.text

    # 3. Analyst asks a question (creates historical conversation citing doc_id)
    q = await client.post("/api/v1/query", headers=analyst_h, json={"query": "What does ZETA-771 require?", "top_k": 5})
    assert q.status_code == 200
    conv_id = q.json()["conversation_id"]
    assert q.json()["citations"]

    # 4. Analyst cannot cancel admin's job
    cancel_attempt = await client.post(f"/api/v1/jobs/{job_id}/cancel", headers=analyst_h)
    assert cancel_attempt.status_code == 403

    # 5. Admin revokes document to private
    perm = await client.put(
        f"/api/v1/documents/{doc_id}/permissions",
        headers=admin_h,
        json={"visibility": "private", "grants": []},
    )
    assert perm.status_code == 200

    # 6. Analyst cannot retrieve it OR view its job OR view its historical answer text!
    s2 = await client.post("/api/v1/search", headers=analyst_h, json={"query": "ZETA-771 hardware tokens", "top_k": 5})
    assert not any(r["document_id"] == doc_id for r in s2.json()["results"])
    assert (await client.get(f"/api/v1/jobs/{job_id}", headers=analyst_h)).status_code == 404

    conv_after = await client.get(f"/api/v1/conversations/{conv_id}", headers=analyst_h)
    assert conv_after.status_code == 200
    asst_msgs = [m for m in conv_after.json()["messages"] if m["role"] == "assistant"]
    assert asst_msgs[0]["redacted"] is True
    assert "dual hardware tokens" not in asst_msgs[0]["content"]
    assert asst_msgs[0]["citations"] == []

    # 6b. Follow-up query inside existing conversation MUST NOT leak revoked historical answer
    follow = await client.post(
        "/api/v1/query",
        headers=analyst_h,
        json={"query": "Summarize what you previously said about rotation days", "conversation_id": conv_id, "top_k": 5},
    )
    assert follow.status_code == 200
    assert "dual hardware tokens" not in follow.json()["answer"]

    # 6c. Cookie-authenticated mutation without matching X-CSRF-Token MUST be rejected (403)
    login_cookie = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.demo_user_email, "password": settings.demo_user_password},
    )
    assert login_cookie.status_code == 200
    assert "access_token" in login_cookie.cookies
    assert "csrf_token" in login_cookie.cookies
    no_csrf = await client.post("/api/v1/conversations", json={"title": "CSRF test"})
    assert no_csrf.status_code == 403

    # 7. Real-stage SSE stream emits stage events & final payload
    stream = await client.post("/api/v1/query/stream", headers=admin_h, json={"query": "ZETA-771 rotation", "top_k": 3})
    assert stream.status_code == 200
    events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
    stages = [e["stage"] for e in events if e["type"] == "stage"]
    assert "retrieving" in stages and "generating" in stages and "validating_citations" in stages
    assert any(e["type"] == "final" for e in events)

    # 8. Delete removes document from retrieval
    assert (await client.delete(f"/api/v1/documents/{doc_id}", headers=admin_h)).status_code == 200
    s3 = await client.post("/api/v1/search", headers=admin_h, json={"query": "ZETA-771 hardware tokens", "top_k": 5})
    assert not any(r["document_id"] == doc_id for r in s3.json()["results"])


@pytest.mark.security
async def test_cross_tenant_isolation_and_feedback_auth(test_client):
    client, settings = test_client
    factory = get_session_factory()
    async with factory() as db:
        org = (await db.execute(select(Organization))).scalars().first()
        role = (await db.execute(select(Role).where(Role.name == RoleName.ADMIN.value))).scalar_one()
        t2 = Tenant(organization_id=org.id, name="Other Tenant", slug="other-tenant")
        db.add(t2)
        await db.flush()
        db.add(
            User(
                tenant_id=t2.id,
                role_id=role.id,
                email="other@tenant2.local",
                full_name="Tenant Two Admin",
                password_hash=hash_password("TenantTwo!Pass9"),
                is_active=True,
            )
        )
        await db.commit()

    admin_tok = await _login(client, settings.demo_admin_email, settings.demo_admin_password)
    t2_tok = await _login(client, "other@tenant2.local", "TenantTwo!Pass9")

    assert (await client.get("/api/v1/documents", headers={"Authorization": f"Bearer {t2_tok}"})).json()["total"] == 0

    # Cross-tenant feedback on tenant 1's message MUST fail closed
    q1 = await client.post("/api/v1/query", headers={"Authorization": f"Bearer {admin_tok}"}, json={"query": "PUMP-104B", "top_k": 3})
    msg_id = q1.json()["message_id"]
    fb = await client.post(
        "/api/v1/feedback",
        headers={"Authorization": f"Bearer {t2_tok}"},
        json={"message_id": msg_id, "rating": -1, "comment": "spoof"},
    )
    assert fb.status_code == 403


@pytest.mark.security
async def test_health_ready_sanitizes_errors_and_admin_cache_clear_is_audited(test_client, monkeypatch):
    client, settings = test_client
    import app.api.routes as routes_mod

    def _boom(_cfg):
        raise RuntimeError("secret-provider-endpoint-token-leak")

    monkeypatch.setattr(routes_mod, "get_embedding_provider", _boom)
    r_degraded = await client.get("/health/ready")
    assert r_degraded.status_code == 503
    body = r_degraded.json()
    assert body["status"] == "degraded"
    assert body["embedding_provider"] == {"ok": False, "detail": "unavailable"}
    assert "secret-provider-endpoint-token-leak" not in r_degraded.text
    assert "indexes" not in body

    monkeypatch.undo()

    admin_tok = await _login(client, settings.demo_admin_email, settings.demo_admin_password)
    admin_h = {"Authorization": f"Bearer {admin_tok}"}
    clr = await client.post("/api/v1/admin/cache/clear", headers=admin_h)
    assert clr.status_code == 200
    overview = await client.get("/api/v1/admin/overview", headers=admin_h)
    assert overview.status_code == 200
    actions = [entry["action"] for entry in overview.json()["audit_logs"]]
    assert "admin.cache.clear" in actions


@pytest.mark.security
async def test_session_revocation_logout_and_logout_all(test_client):
    client, settings = test_client
    tok1 = await _login(client, settings.demo_admin_email, settings.demo_admin_password)
    tok2 = await _login(client, settings.demo_admin_email, settings.demo_admin_password)
    h1 = {"Authorization": f"Bearer {tok1}"}
    h2 = {"Authorization": f"Bearer {tok2}"}

    # Both sessions work initially (including /metrics)
    assert (await client.get("/api/v1/auth/me", headers=h1)).status_code == 200
    assert (await client.get("/metrics", headers=h1)).status_code == 200

    # Logout session 1 -> tok1 immediately rejected everywhere including /metrics, tok2 stays valid
    assert (await client.post("/api/v1/auth/logout", headers=h1)).status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=h1)).status_code == 401
    assert (await client.get("/metrics", headers=h1)).status_code == 401
    assert (await client.get("/api/v1/auth/me", headers=h2)).status_code == 200

    # Logout-all via session 2 revokes tok2 immediately
    res_all = await client.post("/api/v1/auth/logout-all", headers=h2)
    assert res_all.status_code == 200
    assert res_all.json()["revoked_sessions"] >= 1
    assert (await client.get("/api/v1/auth/me", headers=h2)).status_code == 401
    assert (await client.get("/metrics", headers=h2)).status_code == 401


@pytest.mark.security
async def test_logout_requires_csrf_for_cookies_and_fails_closed_on_db_error(test_client, monkeypatch):
    client, settings = test_client
    login_res = await client.post(
        "/api/v1/auth/login",
        json={"email": settings.demo_user_email, "password": settings.demo_user_password},
    )
    assert login_res.status_code == 200
    assert "access_token" in login_res.cookies
    tok = login_res.json()["access_token"]

    # Cookie-authenticated logout without matching X-CSRF-Token must fail closed (403)
    bad_csrf = await client.post("/api/v1/auth/logout")
    assert bad_csrf.status_code == 403

    # DB failure during logout revocation must return 503 with logged_out=False (not silent 200)
    from sqlalchemy.ext.asyncio import AsyncSession

    async def _boom_commit(self):
        raise RuntimeError("simulated-db-outage")

    monkeypatch.setattr(AsyncSession, "commit", _boom_commit)
    err_res = await client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {tok}"})
    assert err_res.status_code == 503
    assert err_res.json() == {"logged_out": False}
    monkeypatch.undo()


@pytest.mark.security
async def test_mid_generation_permission_revocation_discards_answer(test_client, monkeypatch):
    client, settings = test_client
    admin_tok = await _login(client, settings.demo_admin_email, settings.demo_admin_password)
    analyst_tok = await _login(client, settings.demo_user_email, settings.demo_user_password)
    admin_h = {"Authorization": f"Bearer {admin_tok}"}
    analyst_h = {"Authorization": f"Bearer {analyst_tok}"}

    up = await client.post(
        "/api/v1/documents/upload",
        headers=admin_h,
        files={"file": ("midgen.md", b"# MidGen\n\nSecret code OMEGA-442 permits shutdown.\n", "text/markdown")},
        data={"title": "MidGen Secret", "visibility": "tenant", "sync": "true"},
    )
    assert up.status_code == 202
    doc_id = up.json()["document"]["id"]

    import app.api.routes as routes_mod
    from app.generation.engine import generate_grounded_answer as real_gen

    async def _gen_then_revoke(**kwargs):
        out = await real_gen(**kwargs)
        # Simulate permission revocation happening while external LLM was generating
        rev = await client.put(
            f"/api/v1/documents/{doc_id}/permissions",
            headers=admin_h,
            json={"visibility": "private", "grants": []},
        )
        assert rev.status_code == 200
        return out

    monkeypatch.setattr(routes_mod, "generate_grounded_answer", _gen_then_revoke)
    q = await client.post(
        "/api/v1/query",
        headers=analyst_h,
        json={"query": "What does OMEGA-442 permit?", "top_k": 5},
    )
    assert q.status_code == 200
    body = q.json()
    assert body["evidence_status"] == "INSUFFICIENT_EVIDENCE"
    assert body["citations"] == []
    assert "OMEGA-442" not in body["answer"]
    monkeypatch.undo()


@pytest.mark.security
async def test_admin_cannot_append_to_user_conversation_without_persisting_message(test_client):
    client, settings = test_client
    admin_tok = await _login(client, settings.demo_admin_email, settings.demo_admin_password)
    analyst_tok = await _login(client, settings.demo_user_email, settings.demo_user_password)
    admin_h = {"Authorization": f"Bearer {admin_tok}"}
    analyst_h = {"Authorization": f"Bearer {analyst_tok}"}

    q1 = await client.post("/api/v1/query", headers=analyst_h, json={"query": "PUMP-104B limits", "top_k": 3})
    assert q1.status_code == 200
    conv_id = q1.json()["conversation_id"]

    before = await client.get(f"/api/v1/conversations/{conv_id}", headers=analyst_h)
    assert before.status_code == 200
    before_count = len(before.json()["messages"])
    assert before_count == 2

    # Admin can view for audit, but MUST receive 403 on append and leave message count unchanged!
    attempt = await client.post(
        "/api/v1/query",
        headers=admin_h,
        json={"query": "Injected admin follow-up", "conversation_id": conv_id, "top_k": 3},
    )
    assert attempt.status_code == 403

    after = await client.get(f"/api/v1/conversations/{conv_id}", headers=analyst_h)
    assert after.status_code == 200
    assert len(after.json()["messages"]) == before_count
    assert not any("Injected admin follow-up" in m["content"] for m in after.json()["messages"])


async def test_cache_preserves_absence_of_degraded_reranker_fallback(test_client, monkeypatch):
    client, settings = test_client
    analyst_tok = await _login(client, settings.demo_user_email, settings.demo_user_password)
    h = {"Authorization": f"Bearer {analyst_tok}"}

    import app.services.retrieval_service as ret_mod

    calls = 0

    async def _fail_rerank(**kwargs):
        nonlocal calls
        calls += 1
        return [inp.candidate for inp in kwargs["inputs"][: kwargs["top_k"]]], 1.0, True

    orig = ret_mod.rerank_candidates
    monkeypatch.setattr(ret_mod, "rerank_candidates", _fail_rerank)
    r1 = await client.post("/api/v1/search", headers=h, json={"query": "PUMP-104B bearing temp", "top_k": 3, "use_reranker": True})
    assert r1.status_code == 200
    assert r1.json()["used_reranker_fallback"] is True

    # Recover reranker -> because degraded fallback was NOT cached under normal key, next request runs real reranker!
    monkeypatch.setattr(ret_mod, "rerank_candidates", orig)
    r2 = await client.post("/api/v1/search", headers=h, json={"query": "PUMP-104B bearing temp", "top_k": 3, "use_reranker": True})
    assert r2.status_code == 200
    assert r2.json()["used_reranker_fallback"] is False
    assert r2.json()["cache_hit"] is False
    monkeypatch.undo()
