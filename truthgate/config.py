"""Paths and settings. Everything configurable through environment variables."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"            # generated TPC-H CSVs (gitignored)
PGDATA = ROOT / ".pgdata"           # embedded Postgres data dir (gitignored)
CACHE_DIR = ROOT / ".cache" / "llm"  # LLM response cache (gitignored)
RUNS_DIR = ROOT / "runs"
GOLDEN_DIR = ROOT / "golden"
REPORTS_DIR = ROOT / "reports"
FEEDBACK_DIR = ROOT / "feedback"
SEMANTIC_LAYER = Path(__file__).resolve().parent / "semantic_layer.yaml"

MODEL = os.getenv("TRUTHGATE_MODEL", "gemini-3.5-flash-lite")
TPCH_SCALE = float(os.getenv("TPCH_SCALE", "0.1"))
STATEMENT_TIMEOUT_MS = int(os.getenv("TRUTHGATE_STATEMENT_TIMEOUT_MS", "20000"))
LLM_RPM = float(os.getenv("TRUTHGATE_RPM", "60"))  # client-side rate limit
