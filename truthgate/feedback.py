"""Thumbs-down -> regression test.

A thumbs-down lands in an inbox. A person writes the correct SQL, `promote` checks it runs and
appends it to the golden set as a regression question with a frozen answer.
Regression questions are never shown to the model as examples (the prompt has no examples at all),
so fixing them cannot leak the test into the prompt.
"""
import json
import time

from . import config, db
from .golden import EXPECTED_DIR, GOLDEN_FILE, load_golden
from .sqlsafe import check_select_only, execute, rows_hash

INBOX = config.FEEDBACK_DIR / "inbox.jsonl"


def _read_inbox() -> list[dict]:
    if not INBOX.exists():
        return []
    return [json.loads(line) for line in INBOX.read_text(encoding="utf-8").splitlines() if line.strip()]


def record(question: str, sql: str, rating: str, comment: str = "") -> dict:
    config.FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
    items = _read_inbox()
    item = {"id": f"F{len(items) + 1:04d}", "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "question": question,
            "sql": sql, "rating": rating, "comment": comment, "status": "new" if rating == "down" else "ok"}
    with open(INBOX, "a", encoding="utf-8") as f:
        f.write(json.dumps(item) + "\n")
    return item


def promote(feedback_id: str, gold_sql: str, tags: list[str] | None = None) -> str:
    item = next((i for i in _read_inbox() if i["id"] == feedback_id), None)
    if item is None:
        raise ValueError(f"no feedback {feedback_id}")
    ok, why = check_select_only(gold_sql)
    if not ok:
        raise ValueError(f"gold SQL rejected: {why}")
    with db.connect() as conn:
        cols, rows = execute(conn, gold_sql)
    if not rows:
        raise ValueError("gold SQL returned no rows")
    existing = [q["id"] for q in load_golden(GOLDEN_FILE) if q["id"].startswith("R")]
    qid = f"R{len(existing) + 1:03d}"
    sql_block = "\n".join("    " + line for line in gold_sql.strip().splitlines())
    entry = (f"\n- id: {qid}\n  question: {json.dumps(item['question'])}\n"
             f"  tags: {json.dumps(['regression'] + (tags or []))}\n  source: feedback\n"
             f"  feedback_id: {feedback_id}\n  sql: |\n{sql_block}\n")
    with open(GOLDEN_FILE, "a", encoding="utf-8") as f:
        f.write(entry)
    (EXPECTED_DIR / f"{qid}.json").write_text(json.dumps(
        {"id": qid, "columns": cols, "rows": rows, "hash": rows_hash(rows)}, default=str), encoding="utf-8")
    return qid
