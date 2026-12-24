"""Audit logging helper."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import correlation_id_var
from app.models.entities import AuditLog


async def record_audit_event(
    db: AsyncSession,
    *,
    tenant_id: str,
    actor_user_id: str | None,
    action: str,
    resource_type: str,
    resource_id: str = "",
    outcome: str = "success",
    details: dict | None = None,
) -> AuditLog:
    entry = AuditLog(
        tenant_id=tenant_id,
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        correlation_id=correlation_id_var.get("-"),
        details_json=details or {},
    )
    db.add(entry)
    await db.flush()
    return entry
