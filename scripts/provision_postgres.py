"""Bootstrap roles as cluster administrator; migrations never run as runtime users."""
import os

import psycopg
from psycopg import sql

with psycopg.connect(os.environ["POSTGRES_ADMIN_URL"], autocommit=True) as conn:
    for role, variable in (("ctx_migrator", "MIGRATION_PASSWORD"), ("ctx_app", "APP_DATABASE_PASSWORD"),
                           ("ctx_worker", "WORKER_DATABASE_PASSWORD"), ("ctx_dispatch", None)):
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
            conn.execute(sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT").format(sql.Identifier(role)))
        if variable:
            conn.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role), sql.Literal(os.environ[variable])))
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    conn.execute("GRANT USAGE ON SCHEMA public TO ctx_app, ctx_worker, ctx_dispatch, ctx_migrator")
    conn.execute("GRANT CREATE ON SCHEMA public TO ctx_migrator, ctx_dispatch")
    conn.execute("GRANT ctx_dispatch TO ctx_migrator WITH INHERIT FALSE, SET TRUE")
    conn.execute("ALTER DEFAULT PRIVILEGES FOR ROLE ctx_migrator IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ctx_app, ctx_worker")
