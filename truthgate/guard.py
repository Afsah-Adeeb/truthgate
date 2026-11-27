"""The guard: catches SQL that runs cleanly but answers wrong, WITHOUT needing a gold answer.

Two kinds of checks:
1. Lint rules on the SQL tree (sqlglot): known ways to be silently wrong on this schema.
2. Data-mutation invariants: change the data in a way that must NOT change the right answer
   (e.g. add a returned line item), re-run the query inside a rolled-back transaction,
   and flag the query if its answer moved.
"""
import itertools
import threading

import sqlglot
from sqlglot import exp

from . import config
from .compare import results_match
from .prompts import semantic_layer
from .sqlsafe import check_select_only, to_jsonable

# {off} keeps concurrent guard checks from inserting the same keys (which would make them wait on each other)
MUTATIONS = {
    # a returned copy of line 1 for every 7th order: net revenue / units sold must not move
    "returned_line_added": """
        INSERT INTO lineitem
        SELECT l_orderkey, l_partkey, l_suppkey, l_linenumber + {off}, l_quantity, l_extendedprice, l_discount,
               l_tax, 'R', l_linestatus, l_shipdate, l_commitdate, l_receiptdate, l_shipinstruct, l_shipmode, l_comment
        FROM lineitem WHERE l_orderkey % 7 = 0 AND l_linenumber = 1""",
    # an identical extra line on every 7th order: order counts and order values must not move
    "duplicate_line_added": """
        INSERT INTO lineitem
        SELECT l_orderkey, l_partkey, l_suppkey, l_linenumber + {off}, l_quantity, l_extendedprice, l_discount,
               l_tax, l_returnflag, l_linestatus, l_shipdate, l_commitdate, l_receiptdate, l_shipinstruct,
               l_shipmode, l_comment
        FROM lineitem WHERE l_orderkey % 7 = 0 AND l_linenumber = 1""",
    # a 5th supplier for every 7th part: sales metrics must not move (only a bad partsupp join notices)
    "extra_partsupp_added": """
        INSERT INTO partsupp
        SELECT DISTINCT ON (ps_partkey) ps_partkey, ((ps_suppkey + 125 + {slot}) % 1000) + 1,
               ps_availqty, ps_supplycost, ps_comment
        FROM partsupp WHERE ps_partkey % 7 = 0 ORDER BY ps_partkey, ps_suppkey
        ON CONFLICT DO NOTHING""",
}

_slots = itertools.count()
_local = threading.local()


def _slot() -> int:
    if not hasattr(_local, "slot"):
        _local.slot = next(_slots) % 50
    return _local.slot


def invariants_for(question: str) -> list[str]:
    q = question.lower()
    out = []
    for name, rule in semantic_layer()["invariants"].items():
        if any(t in q for t in rule["triggers"]) and not any(x in q for x in rule["exclude"]):
            out.append(name)
    return out


def _direct_tables(sel: exp.Select) -> set[str]:
    srcs = []
    frm = sel.args.get("from_") or sel.args.get("from")
    if frm is not None:
        srcs.append(frm.this)
    for j in sel.args.get("joins") or []:
        srcs.append(j.this)
    return {s.name.lower() for s in srcs if isinstance(s, exp.Table)}


def _own(node: exp.Expression, sel: exp.Select) -> bool:
    return node.find_ancestor(exp.Select) is sel


def lint(question: str, sql: str) -> list[str]:
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:
        return ["SQL could not be parsed"]
    q = question.lower()
    inv = invariants_for(question)
    cols = {c.name.lower() for c in tree.find_all(exp.Column)}
    reasons = []
    if "returned_line_added" in inv and ({"l_extendedprice", "l_quantity"} & cols) and "l_returnflag" not in cols:
        reasons.append("lint: revenue/units question but the SQL never looks at l_returnflag (returned items counted)")
    if ("revenue" in q or "sales" in q or "profit" in q) and "list value" not in q and "before discount" not in q \
            and "l_extendedprice" in cols and "l_discount" not in cols:
        reasons.append("lint: revenue from l_extendedprice without applying l_discount")
    for sel in tree.find_all(exp.Select):
        direct = _direct_tables(sel)
        if {"orders", "lineitem"} <= direct:
            for agg in sel.find_all(exp.Sum, exp.Avg):
                if _own(agg, sel) and any(c.name.lower() == "o_totalprice" for c in agg.find_all(exp.Column)):
                    reasons.append("lint: o_totalprice aggregated after joining lineitem (each order counted once per line)")
                    break
            if "duplicate_line_added" in inv:
                for cnt in sel.find_all(exp.Count):
                    if _own(cnt, sel) and not isinstance(cnt.this, exp.Distinct):
                        reasons.append("lint: counting rows after joining lineitem; orders are counted once per line")
                        break
        if {"lineitem", "partsupp"} <= direct:
            conds = [j.args.get("on") for j in sel.args.get("joins") or []] + [sel.args.get("where")]
            supp_link = False
            for c in conds:
                if c is None:
                    continue
                for eq in c.find_all(exp.EQ):
                    names = {x.name.lower() for x in eq.find_all(exp.Column)}
                    if {"l_suppkey", "ps_suppkey"} <= names:
                        supp_link = True
            if not supp_link:
                reasons.append("lint: lineitem joined to partsupp without the supplier key (rows multiply by 4)")
    return sorted(set(reasons))


def _run_under(conn, sql: str, mutation: str):
    slot = _slot()
    with conn.transaction(force_rollback=True):
        conn.execute(f"SET LOCAL statement_timeout = {config.STATEMENT_TIMEOUT_MS}")
        conn.execute(MUTATIONS[mutation].format(off=100 * (slot + 1), slot=slot))
        cur = conn.execute(sql)
        return [tuple(to_jsonable(v) for v in r) for r in cur.fetchall()]


def mutation_checks(conn, question: str, sql: str, base_rows) -> list[str]:
    reasons = []
    for m in invariants_for(question):
        try:
            rows = _run_under(conn, sql, m)
        except Exception as e:
            reasons.append(f"mutation {m}: query failed under mutation ({type(e).__name__})")
            continue
        if not results_match(base_rows, rows):
            reasons.append(f"mutation {m}: answer changed when data that should not matter was added")
    return reasons


def check(conn, question: str, sql: str, base_rows) -> dict:
    """Guard verdict for one executed query. flags == [] means 'nothing suspicious found'."""
    ok, why = check_select_only(sql)
    if not ok:
        return {"flags": [f"unsafe: {why}"], "invariants": []}
    flags = lint(question, sql)
    if not base_rows:
        flags.append("empty result")
    flags += mutation_checks(conn, question, sql, base_rows)
    return {"flags": flags, "invariants": invariants_for(question)}
