# Golden set changelog

Every change to a gold question or gold SQL, with the reason. This is the honest record of how
often the answer key itself was wrong or weak.

| Date | Question | Change | Why | Found by |
|---|---|---|---|---|
| 2026-11-27 | Q067 | threshold 2000 -> 1800 | gold answer was 0: no part costs above ~1920 at this scale, so any wrong query returning 0 would "pass" | verify: zero-answer check (added after this) |
| 2026-11-27 | Q017 | average discount % -> total discount amount | average discount is 5.00% in every slice of TPC-H, so a query with the wrong date filter still matched | manual review of verify output |
| 2026-11-27 | Q080 | average discount % on returns -> total discount amount on returns | same: 5.00% whether or not the returned filter is applied | manual review of verify output |
| 2026-11-28 | Q031 | added an accepted alternative: month as `'1996-01'` as well as `1` | the model's counts were all correct, but labelled months `'1996-01'`; the eval marked a right answer wrong (eval false negative). Accepted only because it carries the same information. | gold-review list (5/5 samples agreed, all "wrong") |
| 2026-11-28 | Q056 | no change, gold kept | model used ship date because the question says "ship mode"; the semantic layer says a period means order date unless the question names a ship date. A plausible misreading, still wrong by the stated rule | gold-review list (lite31_semantic_k2) |
| 2026-11-28 | Q038, Q096 | no change, gold kept | model divides by orders that have a non-returned line, not by all orders placed; the question says "number of orders placed", so the model is wrong, not the key | gold-review list |
