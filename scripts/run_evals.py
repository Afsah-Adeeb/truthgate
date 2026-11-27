"""Reproduce the README numbers: three configs over all 100 questions."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from truthgate import evaluate  # noqa: E402

# Gemini free tier = 15 requests/minute/model, so sample counts are kept small on purpose.
PLAN = [("semantic", 5, "semantic_k5"), ("schema_only", 1, "schema_only_k1"), ("semantic_t0", 2, "semantic_t0_k2")]

if __name__ == "__main__":
    only = sys.argv[1:]
    for cfg, k, run_id in PLAN:
        if only and run_id not in only:
            continue
        print("->", evaluate.run(cfg, k=k, workers=4, run_id=run_id), flush=True)
