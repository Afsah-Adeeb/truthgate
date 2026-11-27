"""Golden set: load, verify gold SQL, freeze expected results."""
import hashlib
import json
import time

import sqlglot
from sqlglot import exp

from . import config, db
from .compare import results_match
from .sqlsafe import execute, rows_hash

GOLDEN_FILE = config.GOLDEN_DIR / "golden.yaml"
EXPECTED_DIR = config.GOLDEN_DIR / "expected"


def split_for(qid: str) -> str:
    """Fixed before any model run: ids ending in 3, 6, 9 are holdout."""
    return "holdout" if int(qid[1:]) % 10 in (3, 6, 9) else "dev"


def load_golden(path=GOLDEN_FILE) -> list[dict]:
    import yaml
    items = yaml.safe_load(path.read_text(encoding="utf-8"))
    for q in items:
        q.setdefault("split", split_for(q["id"]) if q.get("source") != "feedback" else "regression")
        q["sql"] = q["sql"].strip()
        if q.get("alt_sql"):
            q["alt_sql"] = q["alt_sql"].strip()
    return items


def golden_hash(path=GOLDEN_FILE) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def load_expected(qid: str) -> dict:
    return json.loads((EXPECTED_DIR / f"{qid}.json").read_text(encoding="utf-8"))


def expected_hash() -> str:
    h = hashlib.sha256()
    for p in sorted(EXPECTED_DIR.glob("*.json")):
        e = json.loads(p.read_text(encoding="utf-8"))
        h.update(e["hash"].encode())
        if e.get("accepted"):
            h.update(json.dumps(e["accepted"], default=str).encode())
    return h.hexdigest()[:16]


def is_correct(qid: str, rows) -> bool:
    """Matches the gold answer, or one of its accepted alternative formats."""
    e = load_expected(qid)
    return results_match(e["rows"], rows) or any(results_match(a, rows) for a in e.get("accepted") or [])


def _row_sort_key(row) -> str:
    return json.dumps(row, default=str)


def _tie_at_cutoff(conn, sql: str) -> str:
    """For ORDER BY ... LIMIT n: is row n tied with row n+1 on the first sort key? Then 'top n' is ambiguous."""
    tree = sqlglot.parse_one(sql, read="postgres")
    if not isinstance(tree, exp.Select) or not tree.args.get("limit") or not tree.args.get("order"):
        return ""
    n = int(tree.args["limit"].expression.name)
    key = tree.args["order"].expressions[0].this.copy()
    aliases = {s.alias: s.this for s in tree.expressions if isinstance(s, exp.Alias)}
    if isinstance(key, exp.Column) and key.name in aliases:
        key = aliases[key.name].copy()
    probe = tree.copy()
    probe.set("limit", None)
    probe = probe.select(key.as_("_k"))  # append, so GROUP BY 1 still points at the original column
    rows = execute(conn, probe.sql(dialect="postgres"))[1]
    if len(rows) > n and rows[n - 1][-1] == rows[n][-1]:
        return f"tie at top-{n} cutoff (value {rows[n][-1]})"
    return ""


def verify(write: bool = True) -> list[dict]:
    """Every gold SQL must: run, return rows, no NULLs, be deterministic, agree with alt_sql, no top-N tie."""
    EXPECTED_DIR.mkdir(parents=True, exist_ok=True)
    report = []
    with db.connect() as conn:
        for q in load_golden():
            issues = []
            t0 = time.time()
            try:
                cols, rows = execute(conn, q["sql"])
            except Exception as e:
                report.append({"id": q["id"], "ok": False, "issues": [f"gold SQL failed: {e}"]})
                continue
            ms = int((time.time() - t0) * 1000)
            if not rows:
                issues.append("empty result")
            if any(v is None for r in rows for v in r):
                issues.append("NULL in result")
            if len(rows) == 1 and len(rows[0]) == 1 and rows[0][0] in (0, 0.0):
                issues.append("answer is 0: a wrong query could easily match it")
            if rows_hash(execute(conn, q["sql"])[1]) != rows_hash(rows):
                issues.append("not deterministic")
            if q.get("alt_sql"):
                try:
                    alt_rows = execute(conn, q["alt_sql"])[1]
                    if not results_match(rows, alt_rows):
                        issues.append(f"alt_sql disagrees: gold={rows[:3]} alt={alt_rows[:3]}")
                except Exception as e:
                    issues.append(f"alt_sql failed: {e}")
            tie = _tie_at_cutoff(conn, q["sql"])
            if tie:
                issues.append(tie)
            # accepted alternatives: the same information in another valid format (e.g. '1996-01' vs month 1)
            accepted = []
            for acc in q.get("accept_sql") or []:
                try:
                    acc_rows = execute(conn, acc)[1]
                    if len(acc_rows) != len(rows):
                        issues.append("accepted answer has a different row count than gold")
                    accepted.append(sorted(acc_rows, key=_row_sort_key))
                except Exception as e:
                    issues.append(f"accept_sql failed: {e}")
            if write:
                # stable row order: GROUP BY output order can change between runs, comparison ignores order anyway
                stable = sorted(rows, key=_row_sort_key)
                (EXPECTED_DIR / f"{q['id']}.json").write_text(json.dumps(
                    {"id": q["id"], "columns": cols, "rows": stable, "hash": rows_hash(rows),
                     "accepted": accepted}, default=str), encoding="utf-8")
            report.append({"id": q["id"], "ok": not issues, "issues": issues, "ms": ms,
                           "n_rows": len(rows), "preview": rows[:2]})
    return report
