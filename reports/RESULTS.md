# TruthGate results

All numbers are computed by `python -m truthgate analyze` from the runs in `runs/`. CIs are 95% (bootstrap over questions for means, Wilson for proportions).

## Accuracy

| run | model | questions | samples/q | accuracy (mean of samples) | 95% CI | dev | holdout | SQL errors |
|---|---|---|---|---|---|---|---|---|
| semantic_k5 | gemini-3.5-flash-lite | 99 | 5 | 95.6% | [91.7, 98.6] | 96.2% (n=69) | 94.0% (n=30) | 1.0% |
| lite31_schema_only_k1 | gemini-3.1-flash-lite | 100 | 1 | 67.0% | [58.0, 76.0] | 71.4% (n=70) | 56.7% (n=30) | 0.0% |
| lite31_semantic_k2 | gemini-3.1-flash-lite | 100 | 2 | 97.0% | [94.0, 100.0] | 98.6% (n=70) | 93.3% (n=30) | 0.0% |
| lite31_semantic_t0_k2 | gemini-3.1-flash-lite | 70 | 2 | 98.6% | [95.7, 100.0] | 98.6% (n=70) | - (n=0) | 0.0% |

## Repeatability (same question asked again)

Like-for-like: first two samples of each question.

| run | temperature | same SQL text | same SQL after canonicalizing | same result |
|---|---|---|---|---|
| semantic_k5 | default | 23.2% | 35.4% | 90.9% |
| lite31_semantic_k2 | default | 39.0% | 44.0% | 98.0% |
| lite31_semantic_t0_k2 | 0.0 | 100.0% | 100.0% | 100.0% |

All k samples:

| run | k | same SQL text, all k | same canonical SQL, all k | same result, all k | questions that flip right/wrong | majority-vote accuracy |
|---|---|---|---|---|---|---|
| semantic_k5 | 5 | 6.1% | 14.1% | 89.9% | 6 of 99 | 97.0% [91.5, 99.0] |
| lite31_semantic_k2 | 2 | 39.0% | 44.0% | 98.0% | 0 of 100 | 97.0% [91.5, 99.0] |
| lite31_semantic_t0_k2 | 2 | 100.0% | 100.0% | 100.0% | 0 of 70 | 98.6% [92.3, 99.7] |

## Accuracy by trap type

| tag | semantic_k5 | lite31_schema_only_k1 | lite31_semantic_k2 | lite31_semantic_t0_k2 |
|---|---|---|---|---|
| anti_join | 100.0% (n=3) | 100.0% (n=3) | 100.0% (n=3) | 100.0% (n=3) |
| date_basis | 96.7% (n=6) | 83.3% (n=6) | 100.0% (n=6) | 100.0% (n=3) |
| discount | 100.0% (n=5) | 100.0% (n=5) | 100.0% (n=5) | 100.0% (n=5) |
| distinct | 95.0% (n=8) | 87.5% (n=8) | 100.0% (n=8) | 100.0% (n=4) |
| fanout_orders | 100.0% (n=3) | 66.7% (n=3) | 100.0% (n=3) | 100.0% (n=3) |
| fanout_partsupp | 100.0% (n=1) | 50.0% (n=2) | 100.0% (n=2) | 100.0% (n=2) |
| join | 94.3% (n=7) | 28.6% (n=7) | 100.0% (n=7) | 100.0% (n=5) |
| plain | 100.0% (n=35) | 94.3% (n=35) | 100.0% (n=35) | 100.0% (n=25) |
| ratio | 68.9% (n=9) | 33.3% (n=9) | 77.8% (n=9) | 75.0% (n=4) |
| returns | 90.7% (n=41) | 33.3% (n=42) | 92.9% (n=42) | 96.7% (n=30) |
| top_n | 92.9% (n=14) | 64.3% (n=14) | 100.0% (n=14) | 100.0% (n=11) |

## Guard: catching wrong answers without a gold answer

Counted over unique queries that ran and returned rows (the silent cases). 'Wrong' means the result did not match gold. A 'hidden bug' matches gold today but its answer moved under a data change that leaves the gold answer unchanged.

| run | unique queries | wrong | caught | recall | 95% CI | matched gold | hidden bugs found | false alarms | false-alarm rate | 95% CI |
|---|---|---|---|---|---|---|---|---|---|---|
| semantic_k5 | 275 | 12 | 1 | 8.3% | [1.5, 35.4] | 263 | 2 | 1 | 0.4% | [0.1, 2.1] |
| lite31_schema_only_k1 | 98 | 32 | 29 | 90.6% | [75.8, 96.8] | 66 | 4 | 0 | 0.0% | [0.0, 5.5] |
| lite31_semantic_k2 | 153 | 4 | 0 | 0.0% | [0.0, 49.0] | 149 | 0 | 2 | 1.3% | [0.4, 4.8] |
| lite31_semantic_t0_k2 | 70 | 1 | 0 | 0.0% | [0.0, 79.3] | 69 | 0 | 0 | 0.0% | [0.0, 5.3] |
| all runs | 496 | 49 | 30 | 61.2% | [47.2, 73.6] | 447 | 6 | 2 | 0.4% | [0.1, 1.6] |

Missed (wrong but not flagged): Q005, Q038, Q040, Q056, Q066, Q096  
Hidden bugs (match gold today, flagged by a data mutation): Q061, Q062, Q066, Q068, Q097  
False alarms: Q079

Recall by trap type (all runs):

| tag | caught / wrong |
|---|---|
| date_basis | 1 / 1 |
| distinct | 0 / 1 |
| fanout_orders | 1 / 1 |
| join | 5 / 5 |
| plain | 2 / 2 |
| ratio | 4 / 17 |
| returns | 26 / 44 |
| top_n | 5 / 8 |

## Hold back what can't be verified

Policies: *single sample + guard* shows the first answer only if it ran, returned rows and passed the guard. *vote + guard + agreement* shows the majority answer only if it also has at least 3 of 5 samples agreeing.

| run | policy | answers shown | accuracy when shown | 95% CI |
|---|---|---|---|---|
| semantic_k5 | single sample, always show | 100% | 94.9% | - |
| semantic_k5 | single sample + guard | 98.0% | 96.9% | [91.3, 98.9] |
| semantic_k5 | majority vote, always show | 100% | 97.0% | [91.5, 99.0] |
| semantic_k5 | vote + guard + agreement | 98.0% | 96.9% | [91.3, 98.9] |
| lite31_schema_only_k1 | single sample, always show | 100% | 67.0% | - |
| lite31_schema_only_k1 | single sample + guard | 67.0% | 94.0% | [85.6, 97.7] |
| lite31_semantic_k2 | single sample, always show | 100% | 97.0% | - |
| lite31_semantic_k2 | single sample + guard | 99.0% | 97.0% | [91.5, 99.0] |
| lite31_semantic_t0_k2 | single sample, always show | 100% | 98.6% | - |
| lite31_semantic_t0_k2 | single sample + guard | 100.0% | 98.6% | [92.3, 99.7] |

## Gold answers to re-check

Questions where at least 80% of samples agree with each other but not with gold:

- semantic_k5: Q038, Q096
- lite31_schema_only_k1: none
- lite31_semantic_k2: Q038, Q056, Q096
- lite31_semantic_t0_k2: Q038

## Run manifests

| run | prompt | semantic layer | golden | data snapshot | served model |
|---|---|---|---|---|---|
| semantic_k5 | 6b5d045228a598c1 | 66fe4babab149adc | 2ab3d5750dd19b38 | c3a041ed933ba624 | gemini-3.5-flash-lite |
| lite31_schema_only_k1 | 422704fc3948670c | 66fe4babab149adc | 2ab3d5750dd19b38 | c3a041ed933ba624 | gemini-3.1-flash-lite |
| lite31_semantic_k2 | 6b5d045228a598c1 | 66fe4babab149adc | 2ab3d5750dd19b38 | c3a041ed933ba624 | gemini-3.1-flash-lite |
| lite31_semantic_t0_k2 | 6b5d045228a598c1 | 66fe4babab149adc | 2ab3d5750dd19b38 | c3a041ed933ba624 | gemini-3.1-flash-lite |
