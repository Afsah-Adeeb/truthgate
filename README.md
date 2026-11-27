# TruthGate

A small text-to-SQL engine, plus the quality loop that decides whether its answers can be trusted.

It turns a business question into PostgreSQL, runs it, and then asks: *is this answer actually right?*
It checks against a verified golden set, and it also catches **queries that run cleanly but answer
wrong** without needing a gold answer at all. It measures how repeatable the model is, explains why a
score moved, and **holds back answers it cannot verify** instead of showing a confident wrong chart.

Every number below comes from a real run in `runs/` and is reproduced by `python -m truthgate analyze`.

<!-- RESULTS -->

## How it works

```
question ──► prompt (schema + semantic layer, sorted, no examples) ──► Gemini ──► SQL
                                                                                │
         SELECT-only check ─► read-only execution (timeout) ─► result ◄─────────┘
                                                                 │
     ┌─────────────────── golden set (offline) ──────────────────┤
     │  100 questions, gold SQL verified, frozen answers         │
     │  compare: row/column order ignored, extra columns ok      │
     └───────────────────────────────────────────────────────────┤
     ┌─────────────────── guard (online, no gold needed) ────────┤
     │  lint rules on the SQL tree (sqlglot)                     │
     │  data-mutation invariants in a rolled-back transaction    │
     └───────────────────────────────────────────────────────────┤
     ┌─────────────────── repeatability ─────────────────────────┤
     │  k samples, canonical SQL, majority vote on the result    │
     └───────────────────────────────────────────────────────────┘
                     show the answer  or  "can't verify, held back"
```

### 1. Golden set, verified (`golden/`)
- 100 questions on TPC-H (scale 0.1: 600k line items), written with their gold SQL.
- Trap questions: returned items, discounts, double counting `o_totalprice` after joining line items,
  joining `partsupp` on one key, `COUNT(*)` vs distinct orders, customers with no orders, ratios, date basis.
- **Split fixed before any model run:** ids ending in 3, 6 or 9 are the 30-question holdout.
- `verify-golden` checks every gold SQL: it runs, returns rows, has no NULLs, is deterministic, agrees
  with an independently written `alt_sql` (17 trap questions have one), has no tie at a top-N cutoff,
  and is not a degenerate `0`. Answers are frozen in `golden/expected/` with hashes.
- `golden/CHANGELOG.md` records every fix to the answer key, with the reason.

### 2. The guard: catching silent wrong answers without a gold answer (`truthgate/guard.py`)
- **Lint rules** on the parsed SQL: revenue that never looks at `l_returnflag`, revenue without the
  discount, `SUM(o_totalprice)` after joining `lineitem`, `COUNT(*)` of orders after joining `lineitem`,
  `lineitem`↔`partsupp` joined without the supplier key.
- **Data-mutation invariants:** add data that must not change the right answer, re-run the query inside a
  transaction that is always rolled back, and flag it if the answer moved.
  - add a *returned* copy of a line item → net revenue / units sold must not change
  - add an identical extra line to an order → order counts and order values must not change
  - add a 5th supplier for a part → sales metrics must not change
- Which invariant applies is decided from the question's words (`semantic_layer.yaml`), never from the SQL.
- The guard is checked against the answer key: `validate-guard` must give **zero** flags on all 100 gold queries.

### 3. Repeatability
Each question is asked k times. Measured: same SQL text, same SQL after canonicalizing with sqlglot,
same result. Fixes in the engine: a fixed prompt (sorted schema, no timestamps, no examples), a disk cache
keyed on (model, prompt, question, settings, sample index), and a majority vote on the *result*, with
ties broken by the smallest canonical SQL so the choice itself is deterministic.

### 4. Why did the score move? (`truthgate/diff.py`)
Every run writes `manifest.json`: git sha, code hash, prompt hash, semantic-layer hash, golden-set hash,
expected-answers hash, **data snapshot hash**, model name, **model version actually served**, sampling
settings, library versions. `diff` lists the questions that flipped, runs an exact McNemar test, compares
the manifests and names the cause. `gate` fails a change if a question that was reliably right
(all samples correct) is now usually wrong.

### 5. Thumbs-down becomes a test (`truthgate/feedback.py`)
`POST /feedback` stores a thumbs-down. `python -m truthgate promote F0001 --sql "..."` checks the corrected
SQL runs and appends it to the golden set as a regression question with a frozen answer. Golden questions
are never used as prompt examples (a test enforces this), so fixing a thumbs-down cannot leak the test into the prompt.

### 6. Hold back what can't be verified (`truthgate/engine.py`)
`POST /ask` returns the answer only if the majority result ran, returned rows, passed the guard and at
least 3 of 5 samples agree. Otherwise it returns "Can't verify this answer, so it is held back" with the reasons.

## Run it

```bash
python -m venv .venv && .venv/Scripts/activate      # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                                 # add GEMINI_API_KEY
python -m truthgate setup-db                         # TPC-H into Postgres (embedded, no Docker needed)
python -m truthgate verify-golden                    # check the answer key
python -m truthgate validate-guard                   # guard must not flag gold SQL
pytest -q
python scripts/demo_q1.py                            # Unloq question 1
python scripts/demo_q2.py                            # Unloq question 2 (needs runs/semantic_k5)
python scripts/run_evals.py                          # the three benchmark runs (LLM calls)
python -m truthgate analyze semantic_k5 schema_only_k1 semantic_t0_k2   # writes reports/RESULTS.md
python -m truthgate ask "What was the total revenue in 1994?"
python -m truthgate serve                            # API docs at http://127.0.0.1:8000/docs
```

With Docker: `docker compose up` (Postgres 16 + the API).

## Layout

```
truthgate/   config, db, prompts, llm, sqlsafe, compare, golden, guard, evaluate, analyze,
             diff, report, engine, feedback, api, cli, semantic_layer.yaml
golden/      golden.yaml, expected/ (frozen answers), CHANGELOG.md
runs/        samples.jsonl + manifest.json per run, guard_cache.json
reports/     RESULTS.md, results.json
scripts/     run_evals.py, demo_q1.py, demo_q2.py
tests/       unit, database and feedback tests
```
