"""Compare two runs: which questions flipped, is it more than noise, and what changed underneath.

This is the answer to 'the score jumped overnight with no code change - what happened?'
"""
from .analyze import by_question, result_key, valid
from .evaluate import load_run
from .stats import mcnemar_exact

CAUSES = {
    "model": "a different model name was used",
    "served_model_versions": "the provider served a different model version under the same name",
    "prompt_hash": "the prompt changed",
    "semantic_layer_hash": "the semantic layer (metric definitions) changed",
    "golden_hash": "the golden set (questions or gold SQL) was edited",
    "expected_hash": "the frozen expected answers were re-generated",
    "db_snapshot": "the data under the golden set changed",
    "code_hash": "the code changed",
    "settings": "sampling settings (temperature/seed) changed",
    "versions": "library versions changed",
    "k": "the number of samples changed",
}


def per_question(recs: list[dict], sample: int | None = None) -> dict[str, bool]:
    """sample=None: majority over the run's samples. sample=i: just sample i (one 'run' of the engine)."""
    out = {}
    for q, v in by_question(valid(recs)).items():
        if sample is None:
            out[q] = sum(s["correct"] for s in v) * 2 > len(v)
        else:
            hit = [s["correct"] for s in v if s["sample"] == sample]
            if hit:  # a sample lost to an API error is skipped, not counted as wrong
                out[q] = hit[0]
    return out


def flaky_questions(recs: list[dict]) -> set[str]:
    return {q for q, v in by_question(valid(recs)).items() if len({result_key(s) for s in v}) > 1}


def diff(path_a, path_b, sample_a: int | None = None, sample_b: int | None = None) -> dict:
    ma, ra = load_run(path_a)
    mb, rb = load_run(path_b)
    ca, cb = per_question(ra, sample_a), per_question(rb, sample_b)
    common = sorted(set(ca) & set(cb))
    fixed = [q for q in common if not ca[q] and cb[q]]
    broken = [q for q in common if ca[q] and not cb[q]]
    acc_a = sum(ca[q] for q in common) / len(common)
    acc_b = sum(cb[q] for q in common) / len(common)
    changes = {key: (ma.get(key), mb.get(key)) for key in CAUSES if ma.get(key) != mb.get(key)}
    flaky = flaky_questions(ra) | flaky_questions(rb)
    flips = fixed + broken
    flaky_flips = [q for q in flips if q in flaky]
    p = mcnemar_exact(len(fixed), len(broken))
    lines = []
    if not changes:
        lines.append("Nothing in the manifest changed: same code, prompt, model, golden set and data.")
        lines.append(f"{len(flips)} questions flipped ({len(fixed)} fixed, {len(broken)} broken); "
                     f"McNemar p = {p:.3f}. {len(flaky_flips)} of {len(flips)} flipped questions are flaky "
                     f"(their own samples disagree).")
        lines.append("Verdict: the score moved because the model is nondeterministic. It is noise, not a real change."
                     if p >= 0.05 else "Verdict: significant change with an identical manifest. Look for a hidden "
                     "input not in the manifest (provider-side change, cache, timeouts).")
    else:
        lines.append("What changed underneath:")
        for key, (a, b) in changes.items():
            lines.append(f"  - {CAUSES[key]}: {a} -> {b}")
        lines.append(f"{len(flips)} questions flipped ({len(fixed)} fixed, {len(broken)} broken); McNemar p = {p:.3f}.")
        if "db_snapshot" in changes or "expected_hash" in changes:
            lines.append("Data or expected answers changed: re-verify the golden set before trusting either score.")
    return {"acc_a": acc_a, "acc_b": acc_b, "fixed": fixed, "broken": broken, "p_value": p,
            "manifest_changes": changes, "flaky_flips": flaky_flips, "explanation": lines}


def gate(baseline, candidate) -> dict:
    """Block a change if a question that was reliably right is now usually wrong."""
    mb, rb = load_run(baseline)
    mc, rc = load_run(candidate)
    base_q, cand_q = by_question(valid(rb)), by_question(valid(rc))
    regressions = []
    for q, samples in base_q.items():
        if q not in cand_q:
            continue
        reliably_right = all(s["correct"] for s in samples)
        now_wrong = sum(s["correct"] for s in cand_q[q]) * 2 <= len(cand_q[q])
        if reliably_right and now_wrong:
            regressions.append(q)
    d = diff(baseline, candidate)
    return {"passed": not regressions, "regressions": regressions, "acc_baseline": d["acc_a"],
            "acc_candidate": d["acc_b"], "p_value": d["p_value"]}
