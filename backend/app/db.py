"""Connection pools, migrations, read-only role and test users."""

import hashlib
import logging

from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import config

log = logging.getLogger(__name__)

SEED_TABLES = ("customers", "products", "orders", "order_items")

admin_pool: ConnectionPool | None = None
readonly_pool: ConnectionPool | None = None


def open_pools() -> None:
    global admin_pool, readonly_pool
    admin_pool = ConnectionPool(
        config.DATABASE_URL, min_size=1, max_size=10, kwargs={"row_factory": dict_row}, open=True
    )
    admin_pool.wait(timeout=30)


def open_readonly_pool() -> None:
    """Opened after the role exists. Same host/db as DATABASE_URL, different credentials."""
    global readonly_pool
    ro_conninfo = make_conninfo(
        config.DATABASE_URL, user=config.READONLY_DB_USER, password=config.READONLY_DB_PASSWORD
    )
    readonly_pool = ConnectionPool(ro_conninfo, min_size=1, max_size=10, open=True)
    readonly_pool.wait(timeout=30)


def close_pools() -> None:
    for pool in (readonly_pool, admin_pool):
        if pool is not None:
            pool.close()


def run_migrations() -> None:
    """Apply backend/migrations/*.sql once each, in filename order."""
    with admin_pool.connection() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
        )
        # Serialise concurrent app instances starting at the same time.
        conn.execute("SELECT pg_advisory_xact_lock(724001)")
        applied = {r["name"] for r in conn.execute("SELECT name FROM schema_migrations")}
        for path in sorted(config.MIGRATIONS_DIR.glob("*.sql")):
            if path.name in applied:
                continue
            log.info("applying migration %s", path.name)
            conn.execute(path.read_text())
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))


def ensure_readonly_role() -> None:
    """Create/refresh the role that runs model SQL: SELECT on the four seed tables and nothing else."""
    role = sql.Identifier(config.READONLY_DB_USER)
    with admin_pool.connection() as conn:
        dbname = conn.execute("SELECT current_database() AS d").fetchone()["d"]
        exists = conn.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (config.READONLY_DB_USER,)
        ).fetchone()
        # CREATE ROLE defaults are already NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION.
        # We don't spell those out: on hosted Postgres (Neon, Supabase) the app user is not a superuser,
        # and PG16 refuses to set SUPERUSER/REPLICATION attributes (even to "NO") without superuser.
        if not exists:
            conn.execute(
                sql.SQL("CREATE ROLE {} WITH LOGIN NOCREATEDB NOCREATEROLE PASSWORD {}").format(
                    role, sql.Literal(config.READONLY_DB_PASSWORD)
                )
            )
        else:
            conn.execute(
                sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(role, sql.Literal(config.READONLY_DB_PASSWORD))
            )
        attrs = conn.execute(
            "SELECT rolsuper, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = %s",
            (config.READONLY_DB_USER,),
        ).fetchone()
        if any(attrs.values()):
            raise RuntimeError(f"role {config.READONLY_DB_USER} has elevated privileges; refusing to use it")
        # Defence in depth: even a direct login with this role is read-only and time-limited.
        conn.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role))
        conn.execute(
            sql.SQL("ALTER ROLE {} SET statement_timeout = {}").format(
                role, sql.Literal(f"{config.SQL_STATEMENT_TIMEOUT_MS}ms")
            )
        )
        conn.execute(sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(role))
        conn.execute(sql.SQL("REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {}").format(role))
        conn.execute(sql.SQL("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
        conn.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(dbname), role)
        )
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
        conn.execute(
            sql.SQL("GRANT SELECT ON {} TO {}").format(
                sql.SQL(", ").join(sql.Identifier(t) for t in SEED_TABLES), role
            )
        )


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def ensure_test_users() -> None:
    pairs = [p.split(":", 1) for p in config.TEST_USERS.split(",") if ":" in p]
    with admin_pool.connection() as conn:
        for name, key in pairs:
            conn.execute(
                "INSERT INTO users (name, api_key_hash) VALUES (%s, %s)"
                " ON CONFLICT (name) DO UPDATE SET api_key_hash = EXCLUDED.api_key_hash",
                (name.strip(), hash_key(key.strip())),
            )
