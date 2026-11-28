# TruthGate build plan

Goal: a text-to-SQL engine plus the quality loop around it. Every number in the README must come
from a real run in this repo.

## Stack
Python 3.11, PostgreSQL 16 (embedded via `pgserver` locally, `postgres:16` in Docker/CI),
`sqlglot` (parse, canonicalize, lint), Gemini (`google-genai`), FastAPI, pytest, GitHub Actions.
LLM is behind one small module (`llm.py`) so another provider's client can be swapped in.

## Data
TPC-H scale 0.1 (`tpchgen-cli`): ~600k line items, 150k orders, 15k customers.
Built-in traps: returns (`l_returnflag='R'`, only on lines received before mid-1995),
discounts, `o_totalprice` per order (double counting after joining lineitem),
partsupp needs a two-column join, one third of customers never order.

## Modules (package `truthgate/`)
| File | Job |
|---|---|
| `db.py` | start embedded Postgres or use `DATABASE_URL`; load TPC-H; keys + indexes; data snapshot hash |
| `semantic_layer.yaml` | metric definitions + business rules + invariant keywords |
| `prompts.py` | builds the prompt: sorted schema, optional semantic layer, no timestamps |
| `llm.py` | Gemini call, retries, disk cache keyed on (prompt hash, question, model, config, sample idx) |
| `sqlsafe.py` | SELECT-only check, canonical SQL (sqlglot), read-only execution with timeout |
| `compare.py` | result match: order-insensitive, column-order-insensitive, extra columns allowed, numeric tolerance |
| `golden.py` | load golden set; verify gold SQL (alt SQL agrees, non-empty, no NULLs, deterministic, no tie at top-N cutoff); freeze expected results + hashes |
| `guard.py` | no-gold checks: lint rules + data-mutation invariants run inside a rolled-back transaction |
| `stats.py` | Wilson CI, bootstrap CI, exact McNemar |
| `manifest.py` | run manifest: git sha, prompt hash, semantic-layer hash, golden hash, DB hash, model + served model version, config, SDK versions |
| `evaluate.py` | collect k samples per question per config, execute, score, guard, write `runs/<id>/` |
| `analyze.py` | accuracy + CIs, stability, vote, guard recall / false alarms, hold-back coverage, report |
| `diff.py` | compare two runs: flips, McNemar, manifest diff, cause verdict; `gate` exits 1 on stable regressions |
| `feedback.py` | thumbs-down inbox; `promote` turns one into a verified regression test |
| `api.py` | FastAPI `/ask`, `/feedback`, `/health` |
| `cli.py` | `setup-db`, `verify-golden`, `ask`, `eval`, `analyze`, `diff`, `gate`, `promote`, `serve` |

## Configs measured
- `schema_only`: schema + generic instructions, default temperature, k=1
- `semantic`: + semantic layer, default temperature, k=5
- `semantic_t0`: + temperature 0 and fixed seed, k=2 (does "temp 0" really give the same SQL?)
- (k cut from 5/5/3 because the Gemini free tier allows 15 requests per minute per model)
- `vote` (derived): majority result over the 5 `semantic` samples
- cache: re-run returns identical output by construction (design, not a measured claim)

## Golden set
100 questions (70 dev / 30 holdout; holdout = ids ending 3, 6, 9). Tags: returns, discount,
fanout_orders, fanout_partsupp, distinct, anti_join, ratio, date_basis, top_n, plain.
Trap questions carry an independent `alt_sql`. Holdout is scored once, after the prompt is frozen.
Questions where the model's 5 samples all agree with each other but not with gold are re-reviewed;
gold fixes are logged in `golden/CHANGELOG.md` (honest gold error count).

## Answers to Unloq's two questions
- Q1 (revenue includes returns): `demo_q1.py` + guard recall / false-alarm table.
- Q2 (score jumped, no code change): `demo_q2.py`: (a) two runs, same manifest, different samples
  -> flips are noise (McNemar); (b) data changed under the golden set -> DB hash flags it.

## Order of work
1. env + Gemini check  2. db/prompt/llm/sqlsafe/compare  3. golden set + verify
4. guard/stats/manifest/evaluate/analyze/diff  5. run evals (background)
6. API, feedback, tests, CI, Docker  7. review gold disagreements, README with real numbers

## Not done / limits (kept honest)
- Docker + CI files are not run yet (no Docker on this PC). Workflow parked in `ci/github-actions.yml`
  (GitHub Actions is blocked on the account); move it to `.github/workflows/` to enable.
- Langfuse not wired; traces are local JSONL per run.
- Mutation guard copies 1 in 7 orders, so very narrow filters can miss it.
- Gemini free tier: 15 requests/min and 500/day per model. Main run used gemini-3.5-flash-lite's daily
  quota; comparison runs (schema_only, semantic k=2, temperature 0) ran on gemini-3.1-flash-lite.
- Guard misses misreadings (wrong denominator Q038/Q096, units vs line items Q040, ship vs order date Q056).
  Idea, not built: metamorphic checks with an expected direction (e.g. add an order whose lines are all
  returned: "revenue per order placed" must go down).

## Status (2026-11-28)
All steps done. Numbers in README.md and reports/RESULTS.md. Not pushed to GitHub yet.
