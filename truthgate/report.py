"""Write reports/RESULTS.md from analyze() output. Every number here comes from runs/."""
from . import config


def pct(x):
    return "-" if x is None else f"{100 * x:.1f}%"


def ci(pair):
    return "-" if not pair else f"[{100 * pair[0]:.1f}, {100 * pair[1]:.1f}]"


def write(res: dict) -> str:
    runs = {k: v for k, v in res.items() if not k.startswith("_")}
    L = ["# TruthGate results", "",
         "All numbers are computed by `python -m truthgate analyze` from the runs in `runs/`. "
         "CIs are 95% (bootstrap over questions for means, Wilson for proportions).", ""]
    L += ["## Accuracy", "",
          "| run | model | questions | samples/q | accuracy (mean of samples) | 95% CI | dev | holdout | SQL errors |",
          "|---|---|---|---|---|---|---|---|---|"]
    for rid, r in runs.items():
        s, m = r["summary"], r["manifest"]
        L.append(f"| {rid} | {m['model']} | {s['n_questions']} | {s['k']} | {pct(s['acc_mean'])} | {ci(s['acc_mean_ci'])} "
                 f"| {pct(s['acc_dev'])} (n={s['n_dev']}) | {pct(s['acc_holdout'])} (n={s['n_holdout']}) "
                 f"| {pct(s['exec_error_rate'])} |")
    L += ["", "## Repeatability (same question asked again)", "",
          "Like-for-like: first two samples of each question.", "",
          "| run | temperature | same SQL text | same SQL after canonicalizing | same result |",
          "|---|---|---|---|---|"]
    for rid, r in runs.items():
        s = r["summary"]
        if s["k"] > 1:
            t = r["manifest"]["settings"]["temperature"]
            L.append(f"| {rid} | {'default' if t is None else t} | {pct(s['same_sql_first2'])} "
                     f"| {pct(s['same_canonical_first2'])} | {pct(s['same_result_first2'])} |")
    L += ["", "All k samples:", "",
          "| run | k | same SQL text, all k | same canonical SQL, all k | same result, all k | questions that flip right/wrong | majority-vote accuracy |",
          "|---|---|---|---|---|---|---|"]
    for rid, r in runs.items():
        s = r["summary"]
        if s["k"] > 1:
            L.append(f"| {rid} | {s['k']} | {pct(s['same_sql_all_k'])} | {pct(s['same_canonical_all_k'])} | {pct(s['same_result_all_k'])} "
                     f"| {s['questions_flipping']} of {s['n_questions']} | {pct(s['acc_vote'])} {ci(s['acc_vote_ci'])} |")
    tags = sorted({t for r in runs.values() for t in r["summary"]["by_tag"]})
    L += ["", "## Accuracy by trap type", "", "| tag | " + " | ".join(runs) + " |", "|---|" + "---|" * len(runs)]
    for t in tags:
        cells = []
        for r in runs.values():
            bt = r["summary"]["by_tag"].get(t)
            cells.append("-" if not bt else f"{pct(bt['acc'])} (n={bt['n']})")
        L.append(f"| {t} | " + " | ".join(cells) + " |")
    L += ["", "## Guard: catching wrong answers without a gold answer", "",
          "Counted over unique queries that ran and returned rows (the silent cases). "
          "'Wrong' means the result did not match gold. A 'hidden bug' matches gold today but its answer "
          "moved under a data change that leaves the gold answer unchanged.", "",
          "| run | unique queries | wrong | caught | recall | 95% CI | matched gold | hidden bugs found | false alarms | false-alarm rate | 95% CI |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for rid, r in list(runs.items()) + [("all runs", {"guard": res["_guard_all_runs"]})]:
        g = r["guard"]
        L.append(f"| {rid} | {g['unique_queries']} | {g['wrong']} | {g['caught']} | {pct(g['recall'])} | {ci(g['recall_ci'])} "
                 f"| {g['right']} | {g['latent_bugs']} | {g['false_alarms']} | {pct(g['false_alarm_rate'])} "
                 f"| {ci(g['false_alarm_ci'])} |")
    ga = res["_guard_all_runs"]
    L += ["", f"Missed (wrong but not flagged): {', '.join(ga['missed_questions']) or 'none'}  ",
          f"Hidden bugs (match gold today, flagged by a data mutation): {', '.join(ga['latent_bug_questions']) or 'none'}  ",
          f"False alarms: {', '.join(ga['false_alarm_questions']) or 'none'}"]
    L += ["", "Recall by trap type (all runs):", "", "| tag | caught / wrong |", "|---|---|"]
    for t, v in ga["recall_by_tag"].items():
        L.append(f"| {t} | {v['caught']} / {v['wrong']} |")
    L += ["", "## Hold back what can't be verified", "",
          "Policies: *single sample + guard* shows the first answer only if it ran, returned rows and passed the guard. "
          "*vote + guard + agreement* shows the majority answer only if it also has at least 3 of 5 samples agreeing.", "",
          "| run | policy | answers shown | accuracy when shown | 95% CI |", "|---|---|---|---|---|"]
    for rid, r in runs.items():
        hb = r.get("holdback")
        if not hb:
            continue
        s = r["summary"]
        L.append(f"| {rid} | single sample, always show | 100% | {pct(hb['acc_single_show_all'])} | - |")
        L.append(f"| {rid} | single sample + guard | {pct(hb['single_guard']['coverage'])} | "
                 f"{pct(hb['single_guard']['acc_when_shown'])} | {ci(hb['single_guard']['acc_when_shown_ci'])} |")
        if hb.get("vote_guard"):
            L.append(f"| {rid} | majority vote, always show | 100% | {pct(s['acc_vote'])} | {ci(s['acc_vote_ci'])} |")
            L.append(f"| {rid} | vote + guard + agreement | {pct(hb['vote_guard']['coverage'])} | "
                     f"{pct(hb['vote_guard']['acc_when_shown'])} | {ci(hb['vote_guard']['acc_when_shown_ci'])} |")
    L += ["", "## Gold answers to re-check", "",
          "Questions where at least 80% of samples agree with each other but not with gold:", ""]
    for rid, r in runs.items():
        L.append(f"- {rid}: {', '.join(r['summary'].get('gold_review_candidates') or []) or 'none'}")
    L += ["", "## Run manifests", "", "| run | prompt | semantic layer | golden | data snapshot | served model |",
          "|---|---|---|---|---|---|"]
    for rid, r in runs.items():
        m = r["manifest"]
        L.append(f"| {rid} | {m['prompt_hash']} | {m['semantic_layer_hash']} | {m['golden_hash']} | {m['db_snapshot']} "
                 f"| {', '.join(m['served_model_versions'])} |")
    path = config.REPORTS_DIR / "RESULTS.md"
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    return str(path)
