"""Prompt builder. Deterministic: sorted, no timestamps, no examples taken from the golden set."""
import hashlib
from functools import lru_cache

import yaml

from . import config

BASE = """You write one PostgreSQL query that answers the user's question about this database.

Tables:
{tables}

Output rules:
- Reply with JSON only: {{"sql": "<one SELECT statement>"}}
- Use only the tables and columns listed above.
- Return only the columns needed to answer; put label columns before value columns.
- Add LIMIT only when the question asks for a top N.
- Round money to 2 decimals. Give percentages as 0-100 rounded to 2 decimals.
"""

SEMANTIC = """
Business definitions (follow exactly):
{metrics}

Rules:
{rules}
"""


@lru_cache(maxsize=1)
def semantic_layer() -> dict:
    return yaml.safe_load(config.SEMANTIC_LAYER.read_text(encoding="utf-8"))


def build_system_prompt(use_semantic_layer: bool) -> str:
    sl = semantic_layer()
    tables = "\n".join(f"- {name}: {cols}" for name, cols in sorted(sl["tables"].items()))
    text = BASE.format(tables=tables)
    if use_semantic_layer:
        metrics = "\n".join(f"- {name}: {d}" for name, d in sorted(sl["metrics"].items()))
        rules = "\n".join(f"- {r}" for r in sl["rules"])
        text += SEMANTIC.format(metrics=metrics, rules=rules)
    return text


def prompt_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]
