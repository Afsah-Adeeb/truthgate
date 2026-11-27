# Golden set changelog

Every change to a gold question or gold SQL, with the reason. This is the honest record of how
often the answer key itself was wrong or weak.

| Date | Question | Change | Why | Found by |
|---|---|---|---|---|
| 2026-11-27 | Q067 | threshold 2000 -> 1800 | gold answer was 0: no part costs above ~1920 at this scale, so any wrong query returning 0 would "pass" | verify: zero-answer check (added after this) |
| 2026-11-27 | Q017 | average discount % -> total discount amount | average discount is 5.00% in every slice of TPC-H, so a query with the wrong date filter still matched | manual review of verify output |
| 2026-11-27 | Q080 | average discount % on returns -> total discount amount on returns | same: 5.00% whether or not the returned filter is applied | manual review of verify output |
