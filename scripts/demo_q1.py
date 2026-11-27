"""Unloq's question 1: 'A query returns the right columns but sums revenue including returns.
How would you catch it automatically?'

Run: python scripts/demo_q1.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from truthgate import db, guard  # noqa: E402
from truthgate.compare import results_match  # noqa: E402
from truthgate.sqlsafe import execute  # noqa: E402

RIGHT = """SELECT ROUND(SUM(l_extendedprice * (1 - l_discount)), 2) AS revenue
FROM lineitem JOIN orders ON l_orderkey = o_orderkey
WHERE l_returnflag <> 'R' AND EXTRACT(YEAR FROM o_orderdate) = {year}"""
WRONG = """SELECT ROUND(SUM(l_extendedprice * (1 - l_discount)), 2) AS revenue
FROM lineitem JOIN orders ON l_orderkey = o_orderkey
WHERE EXTRACT(YEAR FROM o_orderdate) = {year}"""


def show(conn, year):
    question = f"What was the total revenue in {year}?"
    right_rows = execute(conn, RIGHT.format(year=year))[1]
    wrong_rows = execute(conn, WRONG.format(year=year))[1]
    print(f"\n=== {question}")
    print(f"correct SQL  -> {right_rows[0][0]:,.2f}")
    print(f"buggy SQL    -> {wrong_rows[0][0]:,.2f}   (same columns, runs cleanly, includes returns)")
    print(f"golden-set check (compare to the right answer): "
          f"{'PASSES - bug invisible' if results_match(right_rows, wrong_rows) else 'fails - bug caught'}")
    v = guard.check(conn, question, WRONG.format(year=year), wrong_rows)
    print("guard on buggy SQL (no gold answer needed):")
    for f in v["flags"]:
        print("   FLAG", f)
    v2 = guard.check(conn, question, RIGHT.format(year=year), right_rows)
    print(f"guard on correct SQL: {'no flags' if not v2['flags'] else v2['flags']}")


if __name__ == "__main__":
    with db.connect() as conn:
        show(conn, 1994)
        # 1997 has no returns in the data yet, so a golden set cannot see this bug. The mutation test still can.
        show(conn, 1997)
