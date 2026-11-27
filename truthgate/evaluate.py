"""Collect k samples per question for one config, execute them, score against the frozen gold results."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import config, db, manifest
from .golden import is_correct, load_golden
from .llm import LLM
from .prompts import build_system_prompt
from .sqlsafe import canonical, check_select_only, execute, rows_hash

CONFIGS = {
    "schema_only": {"semantic_layer": False, "temperature": None, "seed": None},
    "semantic": {"semantic_layer": True, "temperature": None, "seed": None},
    "semantic_t0": {"semantic_layer": True, "temperature": 0.0, "seed": 7},
}

_local = threading.local()


def _conn():
    if getattr(_local, "conn", None) is None or _local.conn.closed:
        _local.conn = db.connect()
    return _local.conn


def run_sql(sql: str) -> dict:
    """Safety check + execute. Returns a dict with exec_ok, rows, error."""
    ok, why = check_select_only(sql)
    if not ok:
        return {"exec_ok": False, "exec_error": f"rejected: {why}", "rows": []}
    try:
        cols, rows = execute(_conn(), sql)
        return {"exec_ok": True, "exec_error": "", "rows": rows, "columns": cols}
    except Exception as e:
        return {"exec_ok": False, "exec_error": f"{type(e).__name__}: {str(e)[:300]}", "rows": []}


def score_sample(q: dict, sql: str) -> dict:
    res = run_sql(sql)
    rec = {"exec_ok": res["exec_ok"], "exec_error": res["exec_error"], "n_rows": len(res["rows"]),
           "rows_hash": rows_hash(res["rows"]) if res["exec_ok"] else "",
           "rows_preview": res["rows"][:3], "canonical_sql": canonical(sql) if sql else ""}
    rec["correct"] = bool(res["exec_ok"] and is_correct(q["id"], res["rows"]))
    return rec


def rescore(run_id: str) -> str:
    """Re-execute a run's stored SQL against the current answer key (no LLM calls)."""
    path = config.RUNS_DIR / run_id
    m, recs = load_run(path)
    qs = {q["id"]: q for q in load_golden()}
    for r in recs:
        if not r.get("gen_error"):
            r.update(score_sample(qs[r["qid"]], r["sql"]))
    with open(path / "samples.jsonl", "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, default=str) + "\n")
    from .golden import expected_hash, golden_hash
    m["golden_hash"], m["expected_hash"] = golden_hash(), expected_hash()
    m["rescored_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    (path / "manifest.json").write_text(json.dumps(m, indent=2), encoding="utf-8")
    return str(path)


def run(config_name: str, k: int = 5, split: str = "all", workers: int = 4, use_cache: bool = True,
        run_id: str | None = None, qids: list[str] | None = None) -> str:
    settings = CONFIGS[config_name]
    system = build_system_prompt(settings["semantic_layer"])
    llm = LLM(temperature=settings["temperature"], seed=settings["seed"])
    qs = [q for q in load_golden() if (split == "all" or q["split"] == split) and (not qids or q["id"] in qids)]
    run_id = run_id or f"{time.strftime('%Y%m%d-%H%M%S')}-{config_name}"
    out = config.RUNS_DIR / run_id
    out.mkdir(parents=True, exist_ok=True)
    tasks = [(q, i) for q in qs for i in range(k)]
    done = [0]
    lock = threading.Lock()

    def one(task):
        q, i = task
        g = llm.generate(system, q["question"], i, use_cache=use_cache)
        rec = {"qid": q["id"], "split": q["split"], "tags": q["tags"], "sample": i, "config": config_name,
               "sql": g.sql, "model_version": g.model_version, "latency_s": g.latency_s,
               "in_tokens": g.in_tokens, "out_tokens": g.out_tokens, "cached": g.cached, "gen_error": g.error}
        if g.error:
            rec.update({"exec_ok": False, "exec_error": "generation failed", "correct": False,
                        "n_rows": 0, "rows_hash": "", "rows_preview": [], "canonical_sql": ""})
        else:
            rec.update(score_sample(q, g.sql))
        with lock:
            done[0] += 1
            if done[0] % 25 == 0 or done[0] == len(tasks):
                print(f"[{config_name}] {done[0]}/{len(tasks)}", flush=True)
        return rec

    with ThreadPoolExecutor(workers) as ex:
        records = list(ex.map(one, tasks))
    with open(out / "samples.jsonl", "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, default=str) + "\n")
    m = manifest.build(config_name, settings, system, llm.model, split, k,
                       [r["model_version"] for r in records])
    (out / "manifest.json").write_text(json.dumps(m, indent=2), encoding="utf-8")
    return str(out)


def load_run(path) -> tuple[dict, list[dict]]:
    from pathlib import Path
    p = Path(path)
    m = json.loads((p / "manifest.json").read_text(encoding="utf-8"))
    recs = [json.loads(line) for line in (p / "samples.jsonl").read_text(encoding="utf-8").splitlines() if line]
    return m, recs
