"""Allowlisted read-only structured SQL & Industrial Intelligence query engine.

Uses independently named and typed SQLAlchemy statements for strict mypy safety.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationAppError
from app.models.entities import IndustrialAlarmEvent, IndustrialAsset, MaintenanceRecord

ALLOWED_TEMPLATES = {
    "alarm_summary_by_priority",
    "chattering_alarms",
    "alarms_by_asset",
    "asset_hierarchy",
    "maintenance_history",
}


async def execute_structured_query(
    db: AsyncSession,
    *,
    tenant_id: str,
    template: str,
    asset_code: str | None = None,
    priority: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Run an allowlisted, parameterized, tenant-isolated read-only analytics query."""
    if template not in ALLOWED_TEMPLATES:
        raise ValidationAppError(
            f"Query template '{template}' is not in allowlist.",
            code="disallowed_query_template",
            details={"allowed": sorted(ALLOWED_TEMPLATES)},
        )
    safe_limit = max(1, min(int(limit), 200))

    if template == "alarm_summary_by_priority":
        count_stmt = (
            select(IndustrialAlarmEvent.priority, func.count(IndustrialAlarmEvent.id))
            .where(IndustrialAlarmEvent.tenant_id == tenant_id)
            .group_by(IndustrialAlarmEvent.priority)
        )
        if asset_code:
            count_stmt = count_stmt.where(IndustrialAlarmEvent.asset_code == asset_code)
        count_rows = (await db.execute(count_stmt)).all()
        total = sum(int(c) for _, c in count_rows)
        return {
            "template": template,
            "method": "deterministic_sql",
            "total_alarms": total,
            "rows": [{"priority": p, "count": int(c)} for p, c in count_rows],
            "provenance": "industrial_alarm_events",
        }

    if template == "chattering_alarms":
        chattering_stmt = (
            select(IndustrialAlarmEvent)
            .where(
                IndustrialAlarmEvent.tenant_id == tenant_id,
                IndustrialAlarmEvent.is_chattering.is_(True),
            )
            .order_by(desc(IndustrialAlarmEvent.occurred_at))
            .limit(safe_limit)
        )
        if asset_code:
            chattering_stmt = chattering_stmt.where(IndustrialAlarmEvent.asset_code == asset_code)
        chattering_events = (await db.execute(chattering_stmt)).scalars().all()
        return {
            "template": template,
            "method": "deterministic_sql",
            "count": len(chattering_events),
            "rows": [
                {
                    "id": e.id,
                    "asset_code": e.asset_code,
                    "alarm_code": e.alarm_code,
                    "priority": e.priority,
                    "message": e.message,
                    "occurred_at": e.occurred_at.isoformat(),
                }
                for e in chattering_events
            ],
            "provenance": "industrial_alarm_events",
        }

    if template == "alarms_by_asset":
        alarm_stmt = (
            select(IndustrialAlarmEvent)
            .where(IndustrialAlarmEvent.tenant_id == tenant_id)
            .order_by(desc(IndustrialAlarmEvent.occurred_at))
            .limit(safe_limit)
        )
        if asset_code:
            alarm_stmt = alarm_stmt.where(IndustrialAlarmEvent.asset_code == asset_code)
        if priority:
            alarm_stmt = alarm_stmt.where(IndustrialAlarmEvent.priority == priority.lower())
        alarm_events = (await db.execute(alarm_stmt)).scalars().all()
        return {
            "template": template,
            "method": "deterministic_sql",
            "count": len(alarm_events),
            "rows": [
                {
                    "id": e.id,
                    "asset_code": e.asset_code,
                    "alarm_code": e.alarm_code,
                    "alarm_type": e.alarm_type,
                    "priority": e.priority,
                    "is_chattering": e.is_chattering,
                    "message": e.message,
                    "occurred_at": e.occurred_at.isoformat(),
                }
                for e in alarm_events
            ],
            "provenance": "industrial_alarm_events",
        }

    if template == "asset_hierarchy":
        asset_stmt = select(IndustrialAsset).where(IndustrialAsset.tenant_id == tenant_id).limit(safe_limit)
        assets = (await db.execute(asset_stmt)).scalars().all()
        return {
            "template": template,
            "method": "deterministic_sql",
            "count": len(assets),
            "rows": [
                {
                    "asset_code": a.asset_code,
                    "name": a.name,
                    "asset_type": a.asset_type,
                    "parent_asset_code": a.parent_asset_code,
                    "location": a.location,
                    "criticality": a.criticality,
                }
                for a in assets
            ],
            "provenance": "industrial_assets",
        }

    maintenance_stmt = (
        select(MaintenanceRecord)
        .where(MaintenanceRecord.tenant_id == tenant_id)
        .order_by(desc(MaintenanceRecord.performed_at))
        .limit(safe_limit)
    )
    if asset_code:
        maintenance_stmt = maintenance_stmt.where(MaintenanceRecord.asset_code == asset_code)
    maintenance_records = (await db.execute(maintenance_stmt)).scalars().all()
    return {
        "template": template,
        "method": "deterministic_sql",
        "count": len(maintenance_records),
        "rows": [
            {
                "work_order_id": r.work_order_id,
                "asset_code": r.asset_code,
                "action_type": r.action_type,
                "summary": r.summary,
                "performed_at": r.performed_at.isoformat(),
            }
            for r in maintenance_records
        ],
        "provenance": "maintenance_records",
    }
