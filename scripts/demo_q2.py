"""Unloq's question 2: 'Your evaluation score jumped overnight with no code change. What happened?'

Two real scenarios, both from runs/semantic_k5 (no new LLM calls):
  A. Same everything, different samples: how far can the score move from nondeterminism alone?
  B. Same SQL, but the data under the golden set changed (late returns booked for 1994).

Run: python scripts/demo_q2.py
"""
import json
import shutil
import sys
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from truthgate import config, db  # noqa: E402
from truthgate.compare import results_match  # noqa: E402
from truthgate.diff import diff, per_question  # noqa: E402
from truthgate.evaluate import load_run  # noqa: E402
from truthgate.golden import load_expected  # noqa: E402
from truthgate.sqlsafe import execute, rows_hash  # noqa: E402

BASE = config.RUNS_DIR / "semantic_k5"


def scenario_a():
    m, recs = load_run(BASE)
    k = m["k"]
    scores = {i: sum(per_question(recs, i).values()) / len(per_question(recs, i)) for i in range(k)}
    print("A. Nothing changed. Five independent runs of the same engine on the same 100 questions:")
    print("   scores:", ", ".join(f"run {i}: {100 * s:.0f}%" for i, s in scores.items()))
    a, b, gap = 0, 1, -1.0
    for i, j in combinations(range(k), 2):
        g = abs(scores[i] - scores[j])
        if g > gap:
            gap = g
            a, b = (i, j) if scores[i] <= scores[j] else (j, i)
    r = diff(BASE, BASE, a, b)
    print(f"   biggest 'overnight jump': run {a} -> run {b} = {100 * r['acc_a']:.0f}% -> {100 * r['acc_b']:.0f}%")
    for line in r["explanation"]:
        print("  ", line)


def scenario_b():
    m, recs = load_run(BASE)
    out = config.RUNS_DIR / "demo_q2_datachange"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    rescored = []
    with db.connect() as conn:
        with conn.transaction(force_rollback=True):
            # late-arriving data: returns booked for 5% of accepted 1994 line items
            conn.execute("""UPDATE lineitem SET l_returnflag = 'R'
                            WHERE l_returnflag = 'A' AND l_orderkey % 20 = 0
                              AND l_orderkey IN (SELECT o_orderkey FROM orders
                                                 WHERE o_orderdate >= DATE '1994-01-01' AND o_orderdate < DATE '1995-01-01')""")
            snap = db.snapshot_hash(conn)
            for r in recs:
                if r["sample"] != 0:
                    continue
                r = dict(r)
                try:
                    rows = execute(conn, r["sql"])[1] if r["exec_ok"] else []
                    r["correct"] = bool(r["exec_ok"] and results_match(load_expected(r["qid"])["rows"], rows))
                    r["rows_hash"] = rows_hash(rows)
                except Exception:
                    r["correct"] = False
                rescored.append(r)
    with open(out / "samples.jsonl", "w", encoding="utf-8") as f:
        for r in rescored:
            f.write(json.dumps(r, default=str) + "\n")
    m2 = dict(m, db_snapshot=snap, k=1)
    (out / "manifest.json").write_text(json.dumps(m2, indent=2), encoding="utf-8")
    m2_base = dict(m, k=1)
    base1 = config.RUNS_DIR / "demo_q2_base"
    shutil.rmtree(base1, ignore_errors=True)
    base1.mkdir()
    with open(base1 / "samples.jsonl", "w", encoding="utf-8") as f:
        for r in recs:
            if r["sample"] == 0:
                f.write(json.dumps(r, default=str) + "\n")
    (base1 / "manifest.json").write_text(json.dumps(m2_base, indent=2), encoding="utf-8")
    r = diff(base1, out)
    print("\nB. Same code, same prompt, same SQL. New returns were booked for 1994 orders overnight:")
    print(f"   score {100 * r['acc_a']:.0f}% -> {100 * r['acc_b']:.0f}%   (questions that flipped: {', '.join(r['broken'] + r['fixed'])})")
    for line in r["explanation"]:
        print("  ", line)
    print("   (the data change was rolled back; the database is untouched)")


if __name__ == "__main__":
    scenario_a()
    scenario_b()
