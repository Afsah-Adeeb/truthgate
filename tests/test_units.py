"""Fast tests: no database, no LLM."""
from truthgate import guard
from truthgate.compare import results_match
from truthgate.golden import load_golden, split_for
from truthgate.prompts import build_system_prompt, prompt_hash
from truthgate.sqlsafe import canonical, check_select_only
from truthgate.stats import mcnemar_exact, wilson


# ---- result comparison ----
def test_match_ignores_row_and_column_order():
    assert results_match([("ASIA", 10.0), ("EUROPE", 5.0)], [(5.0, "EUROPE"), (10.0, "ASIA")])


def test_match_allows_extra_candidate_columns_but_not_missing():
    assert results_match([("Customer#1",)], [(1, "Customer#1", 99.5)])
    assert not results_match([("Customer#1", 99.5)], [("Customer#1",)])


def test_match_numeric_tolerance_covers_rounding_only():
    assert results_match([(123.46,)], [(123.4551,)])
    assert not results_match([(123.46,)], [(123.50,)])


def test_match_row_count_must_agree():
    assert not results_match([(1,)], [(1,), (1,)])


# ---- SQL safety and canonical form ----
def test_rejects_writes_and_multiple_statements():
    assert not check_select_only("DELETE FROM orders")[0]
    assert not check_select_only("DROP TABLE orders")[0]
    assert not check_select_only("SELECT 1; SELECT 2")[0]
    assert check_select_only("WITH t AS (SELECT 1 AS x) SELECT x FROM t")[0]


def test_canonical_ignores_case_and_spacing():
    a = "SELECT SUM(l_quantity) FROM lineitem WHERE l_returnflag <> 'R'"
    b = "select  sum(L_QUANTITY)\nfrom LINEITEM where l_returnflag != 'R'"
    assert canonical(a) == canonical(b)


# ---- statistics ----
def test_wilson_contains_point_estimate():
    lo, hi = wilson(70, 100)
    assert lo < 0.70 < hi
    assert 0.17 < hi - lo < 0.19  # about +/- 9 points at n=100


def test_mcnemar():
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(3, 3) == 1.0
    assert mcnemar_exact(10, 0) < 0.01


# ---- guard lint ----
def test_lint_flags_revenue_with_returns():
    flags = guard.lint("What was the total revenue in 1994?",
                       "SELECT SUM(l_extendedprice*(1-l_discount)) FROM lineitem")
    assert any("l_returnflag" in f for f in flags)


def test_lint_flags_totalprice_fanout():
    sql = ("SELECT SUM(o_totalprice) FROM orders JOIN lineitem ON l_orderkey = o_orderkey "
           "WHERE l_shipmode = 'AIR'")
    assert any("o_totalprice" in f for f in guard.lint("What was the total order value of AIR orders?", sql))


def test_lint_allows_totalprice_with_exists():
    sql = ("SELECT SUM(o_totalprice) FROM orders WHERE EXISTS "
           "(SELECT 1 FROM lineitem WHERE l_orderkey = o_orderkey AND l_shipmode = 'AIR')")
    assert guard.lint("What was the total order value of AIR orders?", sql) == []


def test_lint_flags_partsupp_single_key_join():
    sql = ("SELECT SUM(ps_supplycost * l_quantity) FROM lineitem JOIN partsupp ON ps_partkey = l_partkey "
           "WHERE l_returnflag <> 'R'")
    assert any("supplier key" in f for f in guard.lint("What was the total profit?", sql))


# ---- golden set hygiene ----
def test_split_rule_is_fixed():
    assert split_for("Q003") == "holdout" and split_for("Q010") == "dev"
    qs = [q for q in load_golden() if q["id"].startswith("Q")]
    assert len(qs) == 100 and sum(q["split"] == "holdout" for q in qs) == 30


def test_no_golden_question_leaks_into_prompt():
    prompts = build_system_prompt(True) + build_system_prompt(False)
    for q in load_golden():
        assert q["question"] not in prompts


def test_prompt_is_deterministic():
    assert prompt_hash(build_system_prompt(True)) == prompt_hash(build_system_prompt(True))
