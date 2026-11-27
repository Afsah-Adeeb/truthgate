"""SQL safety, canonical form, and read-only execution."""
import hashlib
import json

import psycopg
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers

from . import config

FORBIDDEN = (exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop, exp.Alter, exp.Command,
             exp.Merge, exp.TruncateTable)


def check_select_only(sql: str) -> tuple[bool, str]:
    if not sql or not sql.strip():
        return False, "empty SQL"
    try:
        stmts = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except Exception as e:
        return False, f"parse error: {str(e)[:120]}"
    if len(stmts) != 1:
        return False, f"expected 1 statement, got {len(stmts)}"
    tree = stmts[0]
    if not isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except, exp.With, exp.Subquery)):
        return False, f"not a SELECT ({type(tree).__name__})"
    if any(tree.find_all(*FORBIDDEN)):
        return False, "contains a write/DDL statement"
    return True, ""


def canonical(sql: str) -> str:
    """Same query written differently (case, spaces, quotes) -> same string."""
    try:
        tree = normalize_identifiers(sqlglot.parse_one(sql, read="postgres"), dialect="postgres")
        return tree.sql(dialect="postgres", normalize=True, comments=False)
    except Exception:
        return " ".join(sql.lower().split())


def to_jsonable(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if hasattr(v, "isoformat"):
        return v.isoformat()
    try:
        return float(v)
    except Exception:
        return str(v)


def rows_hash(rows) -> str:
    """Order-insensitive fingerprint of a result (numbers rounded to 2 decimals)."""
    norm = []
    for r in rows:
        norm.append(json.dumps([round(x, 2) if isinstance(x, float) else x
                                for x in (to_jsonable(v) for v in r)], default=str))
    return hashlib.sha256("\n".join(sorted(norm)).encode()).hexdigest()[:16]


def execute(conn: psycopg.Connection, sql: str, read_only: bool = True,
            timeout_ms: int = config.STATEMENT_TIMEOUT_MS):
    """Run one SELECT. Returns (columns, rows). Raises on error. Always rolls back."""
    with conn.transaction(force_rollback=True):
        if read_only:
            conn.execute("SET TRANSACTION READ ONLY")
        conn.execute(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
        cur = conn.execute(sql)
        cols = [d.name for d in cur.description] if cur.description else []
        rows = [tuple(to_jsonable(v) for v in r) for r in cur.fetchall()]
    return cols, rows
