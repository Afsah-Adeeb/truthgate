"""Thumbs-down -> regression test, end to end, on a temporary copy of the golden set."""
import shutil

import pytest

from truthgate import config, db, feedback, golden


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    try:
        with db.connect() as c:
            c.execute("SELECT 1 FROM orders LIMIT 1")
    except Exception:
        pytest.skip("TPC-H not loaded")
    gfile = tmp_path / "golden.yaml"
    shutil.copy(golden.GOLDEN_FILE, gfile)
    exp_dir = tmp_path / "expected"
    exp_dir.mkdir()
    monkeypatch.setattr(feedback, "GOLDEN_FILE", gfile)
    monkeypatch.setattr(feedback, "EXPECTED_DIR", exp_dir)
    monkeypatch.setattr(feedback, "INBOX", tmp_path / "inbox.jsonl")
    monkeypatch.setattr(config, "FEEDBACK_DIR", tmp_path)
    return gfile, exp_dir


def test_thumbs_down_becomes_regression_question(sandbox):
    gfile, exp_dir = sandbox
    item = feedback.record("How many open orders are there?", "SELECT COUNT(*) FROM orders", "down",
                           "counted all orders, not open ones")
    qid = feedback.promote(item["id"], "SELECT COUNT(*) FROM orders WHERE o_orderstatus = 'O'")
    added = next(q for q in golden.load_golden(gfile) if q["id"] == qid)
    assert added["split"] == "regression" and added["source"] == "feedback"
    assert (exp_dir / f"{qid}.json").exists()


def test_promote_rejects_unsafe_gold_sql(sandbox):
    item = feedback.record("q", "SELECT 1", "down")
    with pytest.raises(ValueError):
        feedback.promote(item["id"], "DELETE FROM orders")
