"""Reproduce the README numbers: three configs over all 100 questions."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from truthgate import evaluate  # noqa: E402

# Gemini free tier: 15 requests/minute and 500 requests/day, per model.
# Run 1 (gemini-3.5-flash-lite) used that model's whole daily quota, so the comparison runs use
# gemini-3.1-flash-lite, all on the same model so they compare fairly with each other:
#   TRUTHGATE_MODEL=gemini-3.1-flash-lite python scripts/run_evals.py lite31
PLANS = {
    "main": [("semantic", 5, "all", "semantic_k5")],
    "lite31": [("schema_only", 1, "all", "lite31_schema_only_k1"),
               ("semantic", 2, "all", "lite31_semantic_k2"),
               ("semantic_t0", 2, "dev", "lite31_semantic_t0_k2")],
}

if __name__ == "__main__":
    plan = sys.argv[1] if len(sys.argv) > 1 else "main"
    for cfg, k, split, run_id in PLANS[plan]:
        print("->", evaluate.run(cfg, k=k, split=split, workers=6, run_id=run_id), flush=True)
