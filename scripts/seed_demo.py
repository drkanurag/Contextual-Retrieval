"""Explicit standalone database seeding script for local development / isolated demos.

Usage:
    backend/.venv/Scripts/python.exe scripts/seed_demo.py
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config.settings import get_settings  # noqa: E402
from app.core.database import create_all_tables, dispose_engine, get_session_factory, init_engine  # noqa: E402
from app.services.bootstrap import seed_database  # noqa: E402


async def main() -> None:
    cfg = get_settings()
    if cfg.app_env in {"production", "staging"}:
        raise RuntimeError("Refusing to seed demo data in staging/production environment.")
    cfg.enable_demo_seed = True
    init_engine(cfg)
    await create_all_tables()
    factory = get_session_factory()
    async with factory() as db:
        await seed_database(db, cfg)
    await dispose_engine()
    print("Demo workspace seeded successfully.")


if __name__ == "__main__":
    asyncio.run(main())
