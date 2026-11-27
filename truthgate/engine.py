"""Answer one live question: sample k SQLs, vote on the result, run the guard, decide whether to show it."""
from collections import Counter

from . import db, guard
from .evaluate import CONFIGS
from .llm import LLM
from .prompts import build_system_prompt
from .sqlsafe import canonical, check_select_only, execute, rows_hash

MIN_AGREEMENT = 3  # of 5


def ask(question: str, k: int = 5, config_name: str = "semantic") -> dict:
    settings = CONFIGS[config_name]
    system = build_system_prompt(settings["semantic_layer"])
    llm = LLM(temperature=settings["temperature"], seed=settings["seed"])
    samples = []
    with db.connect() as conn:
        for i in range(k):
            g = llm.generate(system, question, i)
            s = {"sql": g.sql, "canonical": canonical(g.sql) if g.sql else "", "ok": False, "rows": [], "cols": []}
            safe, _ = check_select_only(g.sql)
            if safe:
                try:
                    s["cols"], s["rows"] = execute(conn, g.sql)
                    s["ok"] = True
                except Exception as e:
                    s["error"] = str(e)[:200]
            s["key"] = rows_hash(s["rows"]) if s["ok"] else "ERR"
            samples.append(s)
        counts = Counter(s["key"] for s in samples)
        top = max(counts.values())
        winner = sorted((s for s in samples if counts[s["key"]] == top), key=_canon)[0]
        reasons = []
        if not winner["ok"]:
            reasons.append("the query failed to run")
        else:
            reasons += guard.check(conn, question, winner["sql"], winner["rows"])["flags"]
        agreement = counts[winner["key"]]
        if agreement < MIN_AGREEMENT:
            reasons.append(f"only {agreement} of {k} samples agree on this answer")
    verified = not reasons
    return {"question": question, "sql": winner["sql"], "columns": winner["cols"], "rows": winner["rows"][:50],
            "agreement": f"{agreement}/{k}", "verified": verified,
            "chart_allowed": verified,
            "message": "verified" if verified else "Can't verify this answer, so it is held back.",
            "reasons": reasons}


def _canon(s):
    return s["canonical"] or "~"
