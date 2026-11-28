# TruthGate

A small text-to-SQL engine, plus the quality loop that decides whether its answers can be trusted.

It turns a business question into PostgreSQL, runs it, and then asks: *is this answer actually right?*
It checks against a verified golden set, and it also catches **queries that run cleanly but answer
wrong** without needing a gold answer at all. It measures how repeatable the model is, explains why a
score moved, and **holds back answers it cannot verify** instead of showing a confident wrong chart.

Every number below comes from a real run in `runs/` and is reproduced by `python -m truthgate analyze`.

## Results (real runs, 95% confidence intervals)

Full tables: [`reports/RESULTS.md`](reports/RESULTS.md). Data: TPC-H, 100 questions (70 dev, 30 holdout).

| What | Result |
|---|---|
| Accuracy, main engine (`gemini-3.5-flash-lite` + semantic layer, 99 questions × 5 samples) | **95.6%** [91.7, 98.6] · dev 96.2% · holdout 94.0% · majority vote 97.0% |
| Semantic layer on vs off (same model, `gemini-3.1-flash-lite`) | **67.0% → 97.0%** · questions involving returns: 33% → 93% · holdout: 56.7% → 93.3% |
| Guard on the engine without a semantic layer (no gold answer used) | caught **29 of 32** wrong queries (90.6% [75.8, 96.8]), **0** false alarms on the 66 that matched gold |
| Guard across all runs | caught 30 of 49 wrong queries (61.2%) · false alarms 2 of 447 (0.4%) · **6 hidden bugs** found in queries that matched gold |
| Hold back what the guard can't verify (no semantic layer) | show all: 67.0% right → show 67% of answers, **94.0% right** [85.6, 97.7] |
| Same question asked twice, default temperature | same SQL text only **23%** (3.5-lite) / 39% (3.1-lite) · same *result* 91% / 98% |
| Same question asked twice, temperature 0 + seed (3.1-lite, 70 questions) | same SQL text 100% |
| Score movement from nondeterminism alone (5 runs, nothing changed) | 95% to 96%, McNemar p = 1.0: noise |
| Regression gate, model swap (3.5-lite k=5 → 3.1-lite k=2) | accuracy flat at 97.0% → 97.0%, but **gate blocks it**: Q056 was right in 5/5 samples, now wrong |

What these numbers say, honestly:
- **The semantic layer does most of the work.** Without it the model counts returned items, skips
  discounts and double counts orders. With it, most remaining errors are misreadings (wrong denominator,
  units instead of line items, ship date instead of order date). The guard was not built for those and misses them.
- **The guard is strong on the bug classes it targets and weak elsewhere.** 90.6% recall where the model
  makes trap errors; about 0 on misreadings. The 49 wrong queries give a wide CI.
- **"Hidden bugs" are the most useful find.** 6 model queries ignored returns and still matched gold, by
  luck of the current data: there are no returns in 1996 (Q066), or the top-ranked nation or brand stays the
  same either way (Q062, Q068). A golden set marks them correct. The data-mutation check shows their answer
  moves once returns arrive, while the gold answer does not.
- **Most "nondeterminism" is cosmetic.** The SQL text changes 61–77% of the time, but the result changes
  2–9% of the time. Measuring SQL text instead of results would overstate the problem.
- Temperature 0 + seed gave identical SQL here, but only 2 samples in the same hour. Some current LLM
  APIs no longer accept a temperature setting at all, so the engine relies on the cache, canonical SQL
  and result voting instead.

## Unloq's two questions, answered with code

**1. "A query returns the right columns but sums revenue including returns. How would you catch it automatically?"**
`python scripts/demo_q1.py`:

```
=== What was the total revenue in 1997?
correct SQL  -> 3,088,568,800.50
buggy SQL    -> 3,088,568,800.50   (same columns, runs cleanly, includes returns)
golden-set check (compare to the right answer): PASSES - bug invisible
guard on buggy SQL (no gold answer needed):
   FLAG lint: revenue/units question but the SQL never looks at l_returnflag (returned items counted)
   FLAG mutation returned_line_added: answer changed when data that should not matter was added
guard on correct SQL: no flags
```
A golden set alone is not enough: 1997 has no returns yet, so the buggy query matches gold. Two checks
that need no gold answer catch it. The first reads the SQL tree. The second adds a returned line item
inside a rolled-back transaction and sees that the "net revenue" moved. Both are validated to raise zero
flags on all 100 gold queries.

**2. "Your evaluation score jumped overnight with no code change. What happened?"**
`python scripts/demo_q2.py`. Every run records everything that can move a score, and `diff` names the cause:

```
A. Nothing changed. Five independent runs of the same engine on the same 100 questions:
   scores: run 0: 95%, run 1: 95%, run 2: 96%, run 3: 96%, run 4: 96%
   Nothing in the manifest changed: same code, prompt, model, golden set and data.
   3 questions flipped (2 fixed, 1 broken); McNemar p = 1.000. 3 of 3 flipped questions are flaky.
   Verdict: the score moved because the model is nondeterministic. It is noise, not a real change.

B. Same code, same prompt, same SQL. New returns were booked for 1994 orders overnight:
   score 95% -> 79%
   What changed underneath:
     - the data under the golden set changed: c3a041ed933ba624 -> 84d79437a2720089
   Data or expected answers changed: re-verify the golden set before trusting either score.
```
Other causes the manifest catches: the provider serving a different model version under the same name
(recorded per response), an edited golden set, re-frozen expected answers, a prompt or semantic-layer edit,
a library upgrade. And a jump that is *too good* is a warning sign. If test questions leaked into prompt
examples the score would rise for the wrong reason; here a test fails if any golden question appears in the prompt.

## The answer key was wrong too, and that is logged

Gold review flags questions where the model's samples agree with each other but not with gold.
4 were flagged. 1 was my error: Q031 marked correct month counts wrong because of the label format,
so an accepted alternative was added. 3 were real model errors (Q038, Q096, Q056) and their gold was kept.
Three weak questions were fixed before any run (answers of 0, or 5.00% in every slice).
All of it is in [`golden/CHANGELOG.md`](golden/CHANGELOG.md).

## Limits

- **Small samples, because of the free tier.** Gemini's free tier allows 15 requests per minute and
  500 per day per model. The main model's daily quota ran out, so the comparison runs use
  `gemini-3.1-flash-lite`, all on that one model so they compare fairly with each other. 12 samples
  were lost to quota errors and are excluded, not counted as wrong (Q100 has no sample in the main run).
- **One clean synthetic dataset.** Real client schemas are messier: more tables, unclear names,
  NULLs and duplicate entities.
- **Hand-written guard rules for this schema.** They were written before any model run and not
  tuned on the results. They do not catch misreadings of the question.
- **Not wired yet.** The Docker and CI files are written but have not been run yet (no Docker on
  this machine). The GitHub Actions workflow is kept in `ci/github-actions.yml`; move it to
  `.github/workflows/` to turn it on. Langfuse is not connected; traces are per-run JSONL.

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
python scripts/run_evals.py main                     # main run (LLM calls)
TRUTHGATE_MODEL=gemini-3.1-flash-lite python scripts/run_evals.py lite31   # comparison runs
python -m truthgate analyze semantic_k5 lite31_schema_only_k1 lite31_semantic_k2 lite31_semantic_t0_k2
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
