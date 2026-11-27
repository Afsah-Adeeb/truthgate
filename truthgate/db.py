"""Database: start Postgres, load TPC-H, hash the data snapshot."""
import csv
import hashlib
import os
import subprocess
import sys
import threading
from pathlib import Path

import psycopg

from . import config

TABLES = ["region", "nation", "supplier", "customer", "part", "partsupp", "orders", "lineitem"]

DDL = """
CREATE TABLE region   (r_regionkey int PRIMARY KEY, r_name text, r_comment text);
CREATE TABLE nation   (n_nationkey int PRIMARY KEY, n_name text, n_regionkey int, n_comment text);
CREATE TABLE supplier (s_suppkey int PRIMARY KEY, s_name text, s_address text, s_nationkey int,
                       s_phone text, s_acctbal numeric(15,2), s_comment text);
CREATE TABLE customer (c_custkey int PRIMARY KEY, c_name text, c_address text, c_nationkey int,
                       c_phone text, c_acctbal numeric(15,2), c_mktsegment text, c_comment text);
CREATE TABLE part     (p_partkey int PRIMARY KEY, p_name text, p_mfgr text, p_brand text, p_type text,
                       p_size int, p_container text, p_retailprice numeric(15,2), p_comment text);
CREATE TABLE partsupp (ps_partkey int, ps_suppkey int, ps_availqty int, ps_supplycost numeric(15,2),
                       ps_comment text, PRIMARY KEY (ps_partkey, ps_suppkey));
CREATE TABLE orders   (o_orderkey bigint PRIMARY KEY, o_custkey int, o_orderstatus text,
                       o_totalprice numeric(15,2), o_orderdate date, o_orderpriority text,
                       o_clerk text, o_shippriority int, o_comment text);
CREATE TABLE lineitem (l_orderkey bigint, l_partkey int, l_suppkey int, l_linenumber int,
                       l_quantity numeric(15,2), l_extendedprice numeric(15,2), l_discount numeric(15,2),
                       l_tax numeric(15,2), l_returnflag text, l_linestatus text, l_shipdate date,
                       l_commitdate date, l_receiptdate date, l_shipinstruct text, l_shipmode text,
                       l_comment text, PRIMARY KEY (l_orderkey, l_linenumber));
"""

INDEXES = """
CREATE INDEX ON lineitem (l_partkey, l_suppkey);
CREATE INDEX ON orders (o_custkey);
CREATE INDEX ON orders (o_orderdate);
CREATE INDEX ON customer (c_nationkey);
CREATE INDEX ON supplier (s_nationkey);
"""

_server = None
_lock = threading.Lock()


def get_uri() -> str:
    """DATABASE_URL if set (Docker/CI), else an embedded Postgres in .pgdata (no admin, no Docker)."""
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    global _server
    with _lock:
        if _server is None:
            import pgserver
            _server = pgserver.get_server(str(config.PGDATA), cleanup_mode=None)
    return _server.get_uri()


def connect(autocommit: bool = True) -> psycopg.Connection:
    return psycopg.connect(get_uri(), autocommit=autocommit)


def generate_tpch(scale: float = config.TPCH_SCALE) -> Path:
    out = config.DATA_DIR / f"sf{scale}"
    if (out / "lineitem.csv").exists():
        return out
    out.mkdir(parents=True, exist_ok=True)
    exe = Path(sys.executable).parent / ("tpchgen-cli.exe" if os.name == "nt" else "tpchgen-cli")
    subprocess.run([str(exe), "csv", "-s", str(scale), f"--output-dir={out}"], check=True)
    return out


def load_tpch(scale: float = config.TPCH_SCALE) -> dict:
    src = generate_tpch(scale)
    with connect() as conn:
        for t in reversed(TABLES):
            conn.execute(f"DROP TABLE IF EXISTS {t}")
        conn.execute(DDL)
        for t in TABLES:
            path = src / f"{t}.csv"
            with open(path, newline="", encoding="utf-8") as f:
                header = next(csv.reader(f))
            cols = ", ".join(header)
            with open(path, "rb") as f, conn.cursor().copy(
                    f"COPY {t} ({cols}) FROM STDIN WITH (FORMAT csv, HEADER true)") as cp:
                while chunk := f.read(1 << 20):
                    cp.write(chunk)
        conn.execute(INDEXES)
        conn.execute("ANALYZE")
        counts = {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABLES}
    return counts


def snapshot_hash(conn: psycopg.Connection) -> str:
    """Cheap fingerprint of every table's content. Changes if any row changes."""
    parts = []
    for t in TABLES:
        n, h = conn.execute(f"SELECT count(*), coalesce(sum(hashtext(x::text)::bigint), 0) FROM {t} x").fetchone()
        parts.append(f"{t}:{n}:{h}")
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]
