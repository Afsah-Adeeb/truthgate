"""Run manifest: everything that can move a score, recorded per run."""
import hashlib
import platform
import subprocess
import time
from importlib.metadata import version

from . import config, db, golden
from .prompts import prompt_hash


def _git(*args) -> str:
    try:
        return subprocess.run(["git", *args], cwd=config.ROOT, capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except Exception:
        return ""


def code_hash() -> str:
    h = hashlib.sha256()
    for p in sorted((config.ROOT / "truthgate").glob("*.py")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def build(config_name: str, settings: dict, system_prompt: str, model: str, split: str, k: int,
          served_versions: list[str]) -> dict:
    with db.connect() as conn:
        snap = db.snapshot_hash(conn)
    return {
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "git_sha": _git("rev-parse", "--short", "HEAD"),
        "git_dirty": bool(_git("status", "--porcelain")),
        "code_hash": code_hash(),
        "config": config_name,
        "settings": settings,
        "k": k,
        "split": split,
        "model": model,
        "served_model_versions": sorted(set(v for v in served_versions if v)),
        "prompt_hash": prompt_hash(system_prompt),
        "semantic_layer_hash": hashlib.sha256(config.SEMANTIC_LAYER.read_bytes()).hexdigest()[:16],
        "golden_hash": golden.golden_hash(),
        "expected_hash": golden.expected_hash(),
        "db_snapshot": snap,
        "versions": {"python": platform.python_version(), "google-genai": version("google-genai"),
                     "sqlglot": version("sqlglot"), "psycopg": version("psycopg")},
    }
