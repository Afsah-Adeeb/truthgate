"""Database tests: need a loaded TPC-H database (python -m truthgate setup-db). No LLM."""
import pytest

from truthgate import db, guard
from truthgate.golden import load_expected, load_golden
from truthgate.sqlsafe import execute


@pytest.fixture(scope="module")
def conn():
    c = db.connect()
    try:
        c.execute("SELECT 1 FROM lineitem LIMIT 1")
    except Exception:
        pytest.skip("TPC-H not loaded")
    yield c
    c.close()


def test_mutations_never_leak_into_the_database(conn):
    before = db.snapshot_hash(conn)
    bad = "SELECT SUM(l_extendedprice*(1-l_discount)) FROM lineitem JOIN orders ON l_orderkey=o_orderkey"
    guard.check(conn, "What was the total revenue?", bad, execute(conn, bad)[1])
    assert db.snapshot_hash(conn) == before


def test_read_only_execution_blocks_writes(conn):
    with pytest.raises(Exception):
        execute(conn, "UPDATE orders SET o_totalprice = 0")


def test_mutation_catches_returns_bug_and_passes_gold(conn):
    q = next(x for x in load_golden() if x["id"] == "Q003")
    bad = ("SELECT ROUND(SUM(l_extendedprice*(1-l_discount)),2) FROM lineitem JOIN orders ON l_orderkey=o_orderkey "
           "WHERE EXTRACT(YEAR FROM o_orderdate)=1994")
    assert guard.mutation_checks(conn, q["question"], bad, execute(conn, bad)[1])
    assert not guard.mutation_checks(conn, q["question"], q["sql"], load_expected("Q003")["rows"])


def test_gold_answers_match_frozen_expected(conn):
    for qid in ("Q001", "Q015", "Q028", "Q079"):
        q = next(x for x in load_golden() if x["id"] == qid)
        from truthgate.compare import results_match
        assert results_match(load_expected(qid)["rows"], execute(conn, q["sql"])[1])
