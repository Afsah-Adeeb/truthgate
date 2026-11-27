"""Turn runs into numbers: accuracy with CIs, stability, vote, guard catch rate, hold-back trade-off."""
import json
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from math import ceil

from . import config, db, guard
from .evaluate import load_run
from .golden import load_golden
from .sqlsafe import execute
from .stats import bootstrap_ci, wilson

TAGS = ["returns", "discount", "fanout_orders", "fanout_partsupp", "distinct", "anti_join", "ratio",
        "date_basis", "top_n", "join", "plain"]


def by_question(recs: list[dict]) -> dict[str, list[dict]]:
    g = defaultdict(list)
    for r in recs:
        g[r["qid"]].append(r)
    for v in g.values():
        v.sort(key=_sample_idx)
    return dict(sorted(g.items()))


def _sample_idx(r):
    return r["sample"]


def result_key(r) -> str:
    return r["rows_hash"] if r["exec_ok"] else "ERR"


def vote(samples: list[dict]) -> dict:
    """Majority answer by result; ties go to the smallest canonical SQL (deterministic)."""
    counts = Counter(result_key(s) for s in samples)
    top = max(counts.values())
    tied = [h for h, c in counts.items() if c == top]
    winners = [s for s in samples if result_key(s) in tied]
    winners.sort(key=_canon_key)
    w = winners[0]
    return {"sample": w, "agreement": counts[result_key(w)], "k": len(samples)}


def _canon_key(s):
    return (s["canonical_sql"] or "~", s["sample"])


def valid(recs: list[dict]) -> list[dict]:
    """Drop samples where the API call itself failed (rate limit / outage): not the model's answer."""
    return [r for r in recs if not r.get("gen_error")]


def summarize(recs: list[dict]) -> dict:
    lost = [r for r in recs if r.get("gen_error")]
    recs = valid(recs)
    qs = by_question(recs)
    n = len(qs)
    k = max(len(v) for v in qs.values())
    per_q = {q: sum(s["correct"] for s in v) / len(v) for q, v in qs.items()}
    s0 = sum(v[0]["correct"] for v in qs.values())
    out = {"n_questions": n, "k": k,
           "acc_sample0": s0 / n, "acc_sample0_ci": wilson(s0, n),
           "acc_mean": sum(per_q.values()) / n, "acc_mean_ci": bootstrap_ci(list(per_q.values())),
           "exec_error_rate": sum(not r["exec_ok"] for r in recs) / len(recs),
           "samples_lost_to_api_errors": len(lost),
           "questions_without_samples": sorted({r["qid"] for r in lost} - set(qs))}
    for split in ("dev", "holdout"):
        vals = [per_q[q] for q, v in qs.items() if v[0]["split"] == split]
        out[f"acc_{split}"] = sum(vals) / len(vals) if vals else None
        out[f"n_{split}"] = len(vals)
        out[f"acc_{split}_ci"] = bootstrap_ci(vals) if vals else None
    out["by_tag"] = {}
    for t in TAGS:
        vals = [per_q[q] for q, v in qs.items() if t in v[0]["tags"]]
        if vals:
            out["by_tag"][t] = {"n": len(vals), "acc": sum(vals) / len(vals)}
    if k > 1:
        same_raw = sum(len({s["sql"] for s in v}) == 1 for v in qs.values())
        same_canon = sum(len({s["canonical_sql"] for s in v}) == 1 for v in qs.values())
        same_result = sum(len({result_key(s) for s in v}) == 1 for v in qs.values())
        flips = sum(0 < sum(s["correct"] for s in v) < len(v) for v in qs.values())
        votes = {q: vote(v) for q, v in qs.items()}
        vc = sum(x["sample"]["correct"] for x in votes.values())
        # first two samples only: a like-for-like comparison between runs with different k
        pairs = [v for v in qs.values() if len(v) >= 2]
        out["n_pairs"] = len(pairs)
        out["same_sql_first2"] = sum(v[0]["sql"] == v[1]["sql"] for v in pairs) / len(pairs)
        out["same_canonical_first2"] = sum(v[0]["canonical_sql"] == v[1]["canonical_sql"] for v in pairs) / len(pairs)
        out["same_result_first2"] = sum(result_key(v[0]) == result_key(v[1]) for v in pairs) / len(pairs)
        out.update({"same_sql_all_k": same_raw / n, "same_canonical_all_k": same_canon / n,
                    "same_result_all_k": same_result / n, "questions_flipping": flips,
                    "acc_vote": vc / n, "acc_vote_ci": wilson(vc, n)})
        need = ceil(0.8 * k)
        review = []
        for q, v in qs.items():
            c = Counter(result_key(s) for s in v if s["exec_ok"])
            if c:
                h, cnt = c.most_common(1)[0]
                if cnt >= need and not any(s["correct"] for s in v if result_key(s) == h):
                    review.append(q)
        out["gold_review_candidates"] = review
    return out


# ---------- guard evaluation ----------

_local = threading.local()


def _conn():
    if getattr(_local, "conn", None) is None:
        _local.conn = db.connect()
    return _local.conn


def guard_cache_path():
    return config.RUNS_DIR / "guard_cache.json"


def run_guard(all_recs: list[dict], questions: dict[str, str], workers: int = 4) -> dict:
    """Guard verdict per unique (question, canonical SQL) among executed, non-empty samples."""
    path = guard_cache_path()
    cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    todo = {}
    for r in all_recs:
        if r["exec_ok"] and r["n_rows"] > 0:
            key = f"{r['qid']}||{r['canonical_sql']}"
            if key not in cache:
                todo[key] = r

    def one(item):
        key, r = item
        conn = _conn()
        try:
            rows = execute(conn, r["sql"])[1]
            return key, guard.check(conn, questions[r["qid"]], r["sql"], rows)
        except Exception as e:  # e.g. a slow query that times out on re-run: reported as 'not checked'
            return key, {"flags": [], "invariants": [], "error": f"{type(e).__name__}: {str(e)[:120]}"}

    with ThreadPoolExecutor(workers) as ex:
        for key, verdict in ex.map(one, todo.items()):
            cache[key] = verdict
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    return cache


def guard_metrics(recs: list[dict], cache: dict) -> dict:
    """Over unique wrong/right queries that ran and returned rows (the 'silent' cases)."""
    seen = {}
    not_checked = 0
    for r in recs:
        if r["exec_ok"] and r["n_rows"] > 0:
            key = f"{r['qid']}||{r['canonical_sql']}"
            if cache[key].get("error"):
                not_checked += key not in seen
                seen[key] = None
            else:
                seen[key] = r
    seen = {k: v for k, v in seen.items() if v is not None}
    tp = fn = fp = tn = latent = 0
    by_tag = defaultdict(lambda: [0, 0])  # tag -> [caught, wrong]
    misses, latent_q, alarm_q = [], [], []
    for key, r in seen.items():
        flags = cache[key]["flags"]
        flagged = bool(flags)
        if not r["correct"]:
            tp += flagged
            fn += not flagged
            for t in r["tags"]:
                by_tag[t][0] += flagged
                by_tag[t][1] += 1
            if not flagged:
                misses.append(r["qid"])
        elif flagged and any(f.startswith("mutation") for f in flags):
            # Matches gold today, but its answer moved under a data change that leaves the gold answer
            # unchanged (validate-guard proves gold is invariant). So it diverges from gold on plausible
            # data: a hidden bug the golden set cannot see, not a false alarm.
            latent += 1
            latent_q.append(r["qid"])
        elif flagged:
            fp += 1
            alarm_q.append(r["qid"])
        else:
            tn += 1
    right = fp + tn + latent
    return {"unique_queries": len(seen), "not_checked": not_checked, "wrong": tp + fn, "right": right,
            "caught": tp, "missed": fn, "latent_bugs": latent, "false_alarms": fp,
            "recall": tp / (tp + fn) if tp + fn else None, "recall_ci": wilson(tp, tp + fn),
            "false_alarm_rate": fp / right if right else None, "false_alarm_ci": wilson(fp, right),
            "recall_by_tag": {t: {"caught": c, "wrong": w} for t, (c, w) in sorted(by_tag.items())},
            "missed_questions": sorted(set(misses)), "latent_bug_questions": sorted(set(latent_q)),
            "false_alarm_questions": sorted(set(alarm_q))}


def holdback(recs: list[dict], cache: dict) -> dict:
    """Policy: show an answer only if the voted answer ran, returned rows, passed the guard,
    and at least 3 of 5 samples agree. Otherwise say 'can't verify'."""
    qs = by_question(valid(recs))
    shown = shown_correct = 0
    single_shown = single_correct = 0
    for q, v in qs.items():
        w = vote(v)
        s = w["sample"]
        key = f"{s['qid']}||{s['canonical_sql']}"
        ok = s["exec_ok"] and s["n_rows"] > 0 and not cache.get(key, {"flags": ["?"]})["flags"]
        if ok and w["agreement"] >= 3:
            shown += 1
            shown_correct += s["correct"]
        s0 = v[0]
        key0 = f"{s0['qid']}||{s0['canonical_sql']}"
        if s0["exec_ok"] and s0["n_rows"] > 0 and not cache.get(key0, {"flags": ["?"]})["flags"]:
            single_shown += 1
            single_correct += s0["correct"]
    n = len(qs)
    k = max(len(v) for v in qs.values())
    return {"n": n,
            "acc_single_show_all": sum(v[0]["correct"] for v in qs.values()) / n,
            "vote_guard": None if k < 3 else {
                "coverage": shown / n, "shown": shown, "acc_when_shown": shown_correct / shown if shown else None,
                "acc_when_shown_ci": wilson(shown_correct, shown)},
            "single_guard": {"coverage": single_shown / n, "shown": single_shown,
                             "acc_when_shown": single_correct / single_shown if single_shown else None,
                             "acc_when_shown_ci": wilson(single_correct, single_shown)}}


def analyze(run_ids: list[str]) -> dict:
    questions = {q["id"]: q["question"] for q in load_golden()}
    runs = {rid: load_run(config.RUNS_DIR / rid) for rid in run_ids}
    all_recs = [r for _, recs in runs.values() for r in recs]
    cache = run_guard(all_recs, questions)
    result = {}
    for rid, (m, recs) in runs.items():
        result[rid] = {"manifest": m, "summary": summarize(recs), "guard": guard_metrics(recs, cache),
                       "holdback": holdback(recs, cache)}
    result["_guard_all_runs"] = guard_metrics(all_recs, cache)
    config.REPORTS_DIR.mkdir(exist_ok=True)
    (config.REPORTS_DIR / "results.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    return result
