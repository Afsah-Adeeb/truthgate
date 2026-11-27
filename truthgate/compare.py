"""Does a candidate result answer the question the same way the gold result does?

- row order ignored, column order ignored
- extra candidate columns allowed (e.g. a key next to the name), missing ones are not
- numbers equal within 0.006 (covers ROUND(x, 2) vs unrounded), strings trimmed
"""
from itertools import product

TOL = 0.006


def _norm(v):
    if v is None:
        return ("z", "")
    if isinstance(v, bool):
        return ("n", float(v))
    if isinstance(v, (int, float)):
        return ("n", float(v))
    s = str(v).strip()
    try:
        return ("n", float(s)) if s and s.replace(".", "", 1).replace("-", "", 1).isdigit() else ("s", s)
    except ValueError:
        return ("s", s)


def _key(cell):
    tag, val = cell
    return (tag, round(val, 2) if tag == "n" else val)


def _cell_eq(a, b):
    if a[0] != b[0]:
        return False
    if a[0] == "n":
        return abs(a[1] - b[1]) <= TOL + 1e-9 * max(abs(a[1]), abs(b[1]))
    return a[1] == b[1]


def _row_key(row):
    return tuple(_key(c) for c in row)


def _multiset_eq(xs, ys):
    if len(xs) != len(ys):
        return False
    xs = sorted(xs, key=_row_key)
    ys = sorted(ys, key=_row_key)
    return all(len(a) == len(b) and all(_cell_eq(p, q) for p, q in zip(a, b)) for a, b in zip(xs, ys))


def results_match(gold_rows, cand_rows) -> bool:
    if len(gold_rows) != len(cand_rows):
        return False
    if not gold_rows:
        return True
    g = [[_norm(v) for v in r] for r in gold_rows]
    c = [[_norm(v) for v in r] for r in cand_rows]
    ng, nc = len(g[0]), len(c[0])
    if nc < ng:
        return False
    # column-wise prefilter: which candidate columns could be each gold column?
    options = []
    for gi in range(ng):
        gcol = [[r[gi]] for r in g]
        opts = [ci for ci in range(nc) if _multiset_eq(gcol, [[r[ci]] for r in c])]
        if not opts:
            return False
        options.append(opts)
    for combo in product(*options):
        if len(set(combo)) != ng:
            continue
        if _multiset_eq(g, [[r[ci] for ci in combo] for r in c]):
            return True
    return False
