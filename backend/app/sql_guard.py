"""Validate and run model-generated SQL.

Layers of protection (any one failing stops the query):
1. Text checks: no comments, no ';' (so no second statement), no '$' (no dollar quoting), size limit.
2. Parse with sqlglot: exactly one statement, and it must be a SELECT (or UNION/INTERSECT/EXCEPT of SELECTs).
   No SELECT INTO, no FOR UPDATE, no write/DDL nodes anywhere in the tree.
3. Every table referenced must be one of the four seed tables (CTE names excepted). No schema except public.
4. Dangerous functions (pg_sleep, set_config, query_to_xml, dblink, lo_*, pg_* ...) are blocked.
5. Execution happens on a separate read-only role that only has SELECT on the four tables,
   inside a READ ONLY transaction with a statement timeout, wrapped in an outer LIMIT.
Rejected SQL never reaches the database.
"""

import re
from dataclasses import dataclass, field

import psycopg
import sqlglot
from sqlglot import exp

from . import config, db

ALLOWED_TABLES = {"customers", "products", "orders", "order_items"}

BLOCKED_FUNCTION_PREFIXES = (
    "pg_", "lo_", "dblink", "set_config", "current_setting", "txid_",
    "query_to_xml", "table_to_xml", "cursor_to_xml", "schema_to_xml", "database_to_xml",
    "nextval", "setval", "currval", "generate_series", "exploding_generate_series",
)

FORBIDDEN_NODES = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter,
    exp.Command, exp.Into, exp.Lock, exp.Set, exp.Transaction, exp.Commit, exp.Rollback,
    exp.Copy, exp.TruncateTable, exp.Grant,
)


class SqlRejected(Exception):
    """The SQL failed validation. It was not sent to the database."""


class SqlExecutionError(Exception):
    """The SQL passed validation but Postgres returned an error (bad column, timeout...)."""


@dataclass
class SqlResult:
    sql: str                      # the exact text sent to Postgres
    columns: list[str]
    rows: list[dict] = field(default_factory=list)
    truncated: bool = False


def validate(raw: str) -> str:
    """Return the cleaned SELECT, or raise SqlRejected with a short reason."""
    if not isinstance(raw, str) or not raw.strip():
        raise SqlRejected("empty SQL")
    sql = raw.strip()
    if sql.endswith(";"):
        sql = sql[:-1].rstrip()   # one trailing semicolon is harmless, drop it
    if len(sql) > 4000:
        raise SqlRejected("SQL is too long")
    if "--" in sql or "/*" in sql or "*/" in sql:
        raise SqlRejected("comments are not allowed")
    if ";" in sql:
        raise SqlRejected("only one statement is allowed")
    if "$" in sql:
        raise SqlRejected("dollar quoting and parameters are not allowed")

    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.ParseError:
        raise SqlRejected("SQL could not be parsed")
    except Exception:
        raise SqlRejected("SQL could not be parsed")
    if len(statements) != 1:
        raise SqlRejected("only one statement is allowed")
    tree = statements[0]

    if not isinstance(tree, (exp.Select, exp.SetOperation)):
        raise SqlRejected("only SELECT statements are allowed")
    bad = next(tree.find_all(*FORBIDDEN_NODES), None)
    if bad is not None:
        raise SqlRejected(f"{type(bad).__name__.upper()} is not allowed")

    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        name = (table.name or "").lower()
        if not name:
            raise SqlRejected("table functions are not allowed")
        if table.catalog or (table.db and table.db.lower() != "public"):
            raise SqlRejected(f"schema-qualified table '{table.sql()}' is not allowed")
        if name in cte_names and not table.db:
            continue
        if name not in ALLOWED_TABLES:
            raise SqlRejected(f"table '{name}' is not allowed; use only {', '.join(sorted(ALLOWED_TABLES))}")

    for func in tree.find_all(exp.Func):
        fname = (func.name if isinstance(func, exp.Anonymous) else func.sql_name()).lower()
        if fname.startswith(BLOCKED_FUNCTION_PREFIXES):
            raise SqlRejected(f"function '{fname}' is not allowed")

    return sql


def _unique_names(names: list[str]) -> list[str]:
    """['id', 'id', 'name'] -> ['id', 'id_2', 'name'], so no column is lost when rows become dicts."""
    seen: dict[str, int] = {}
    out = []
    for n in names:
        seen[n] = seen.get(n, 0) + 1
        out.append(n if seen[n] == 1 else f"{n}_{seen[n]}")
    return out


def execute(validated_sql: str) -> SqlResult:
    """Run an already-validated SELECT as the read-only role."""
    limit = config.SQL_MAX_ROWS
    wrapped = f"SELECT * FROM (\n{validated_sql}\n) AS q\nLIMIT {limit + 1}"
    try:
        with db.readonly_pool.connection() as conn:
            with conn.transaction():
                conn.execute("SET TRANSACTION READ ONLY")
                conn.execute(f"SET LOCAL statement_timeout = {int(config.SQL_STATEMENT_TIMEOUT_MS)}")
                cur = conn.execute(wrapped)
                columns = _unique_names([d.name for d in cur.description])
                raw_rows = cur.fetchall()
    except psycopg.errors.QueryCanceled:
        raise SqlExecutionError(f"query exceeded the {config.SQL_STATEMENT_TIMEOUT_MS} ms timeout")
    except psycopg.errors.InsufficientPrivilege:
        raise SqlExecutionError("permission denied for the read-only role")
    except psycopg.Error as e:
        msg = (e.diag.message_primary if getattr(e, "diag", None) else None) or "database error"
        raise SqlExecutionError(re.sub(r"\s+", " ", msg)[:300])

    truncated = len(raw_rows) > limit
    rows = [dict(zip(columns, r)) for r in raw_rows[:limit]]
    return SqlResult(sql=wrapped, columns=columns, rows=rows, truncated=truncated)
