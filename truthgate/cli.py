"""Command line: python -m truthgate <command>"""
import argparse
import json
import sys

from . import config


def main(argv=None):
    p = argparse.ArgumentParser(prog="truthgate")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup-db", help="generate TPC-H and load it into Postgres")
    sub.add_parser("verify-golden", help="check every gold SQL and freeze expected answers")
    sub.add_parser("validate-guard", help="gold SQL must pass the guard (no false alarms on known-good SQL)")
    a = sub.add_parser("ask", help="answer one question")
    a.add_argument("question")
    a.add_argument("--k", type=int, default=5)
    e = sub.add_parser("eval", help="run the benchmark for one config")
    e.add_argument("--config", default="semantic", choices=["schema_only", "semantic", "semantic_t0"])
    e.add_argument("--k", type=int, default=5)
    e.add_argument("--split", default="all", choices=["all", "dev", "holdout", "regression"])
    e.add_argument("--run-id")
    e.add_argument("--workers", type=int, default=4)
    e.add_argument("--no-cache", action="store_true")
    an = sub.add_parser("analyze", help="compute all metrics for runs and write reports/")
    an.add_argument("run_ids", nargs="+")
    d = sub.add_parser("diff", help="compare two runs and explain what changed")
    d.add_argument("run_a")
    d.add_argument("run_b")
    d.add_argument("--sample-a", type=int)
    d.add_argument("--sample-b", type=int)
    g = sub.add_parser("gate", help="exit 1 if a reliably-right question regressed")
    g.add_argument("baseline")
    g.add_argument("candidate")
    pr = sub.add_parser("promote", help="turn a thumbs-down into a regression test")
    pr.add_argument("feedback_id")
    pr.add_argument("--sql", required=True)
    s = sub.add_parser("serve", help="start the HTTP API")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--host", default="127.0.0.1")
    args = p.parse_args(argv)

    if args.cmd == "setup-db":
        from . import db
        print(db.load_tpch())
        with db.connect() as conn:
            print("snapshot", db.snapshot_hash(conn))
    elif args.cmd == "verify-golden":
        from . import golden
        rep = golden.verify()
        bad = [r for r in rep if not r["ok"]]
        print(f"{len(rep)} gold queries checked, {len(bad)} with issues")
        for r in bad:
            print(r["id"], r["issues"])
        sys.exit(1 if bad else 0)
    elif args.cmd == "validate-guard":
        from . import db, guard
        from .golden import load_expected, load_golden
        bad = []
        with db.connect() as conn:
            for q in load_golden():
                flags = guard.check(conn, q["question"], q["sql"], load_expected(q["id"])["rows"])["flags"]
                if flags:
                    bad.append((q["id"], flags))
        print(f"guard false alarms on gold SQL: {len(bad)}")
        for b in bad:
            print(b)
        sys.exit(1 if bad else 0)
    elif args.cmd == "ask":
        from . import engine
        print(json.dumps(engine.ask(args.question, k=args.k), indent=2, default=str))
    elif args.cmd == "eval":
        from . import evaluate
        print(evaluate.run(args.config, k=args.k, split=args.split, workers=args.workers,
                           use_cache=not args.no_cache, run_id=args.run_id))
    elif args.cmd == "analyze":
        from . import analyze, report
        res = analyze.analyze(args.run_ids)
        path = report.write(res)
        print("wrote", path)
    elif args.cmd == "diff":
        from . import diff
        r = diff.diff(config.RUNS_DIR / args.run_a, config.RUNS_DIR / args.run_b, args.sample_a, args.sample_b)
        print(f"accuracy {r['acc_a']:.1%} -> {r['acc_b']:.1%}")
        print("\n".join(r["explanation"]))
    elif args.cmd == "gate":
        from . import diff
        r = diff.gate(config.RUNS_DIR / args.baseline, config.RUNS_DIR / args.candidate)
        print(json.dumps(r, indent=2))
        sys.exit(0 if r["passed"] else 1)
    elif args.cmd == "promote":
        from . import feedback
        print("added", feedback.promote(args.feedback_id, args.sql))
    elif args.cmd == "serve":
        import uvicorn
        uvicorn.run("truthgate.api:app", host=args.host, port=args.port)
