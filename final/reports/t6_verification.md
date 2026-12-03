# T6 · Verification: our FedInvest noise vs the authors' series

## Short answer

**Pass.** On the 228 dates both series have (month-ends 2008-09 → 2025-11, plus daily Dec 2025), the
level correlation is **0.992** (bar: 0.8), Spearman 0.93, and month-to-month changes correlate 0.90.
Spikes land on the same dates in Mar 2020 (peak 2020-03-16) and Mar 2023 (peak 2023-03-13). Our series is
**lower by 0.30 bp on average** (median −0.29, −0.28 in calm periods): our fit uses the buy/sell mid and
drops notes/bonds with no mid, which T3 showed moves the level by 0.2–0.4 bp. The slope of ours on the authors'
is 1.02, so this is a level shift, not a scale difference. That shift is the **splice offset**; it is now set
to +0.28 bp in `agent/daily_run_config.json`.

Caveats:
- The overlap is mostly one sample per month, so the "same days" test is weak. The GFC peak is the
  2008-10-31 month-end in the authors' series and 2008-11-28 in ours; both are inside the stress period.
- Correlation is carried by the crises. In calm years it is weaker (2015 0.34, 2018 0.55, 2023 0.48, with
  few and tightly bunched points), so small-signal moves should not be over-read.
- Mar 2023 peak is 3.1 bp ours vs 4.9 bp theirs: same date, smaller spike.
- 2025-04: the authors' peak sample is 04-30, ours 04-09 (only two shared dates that month).

## Numbers (`data/processed/t6_stats.json`, `uv run python -m final.noise.verify_series`)

| | |
|---|---|
| shared dates | 228 (2008-09-30 → 2025-12-31) |
| level corr / Spearman / change corr | 0.992 / 0.929 / 0.895 |
| mean / median difference (ours − authors) | −0.304 / −0.288 bp |
| calm-period (authors below their 75th pct) median diff | −0.276 bp |
| 2023–25 median diff | −0.218 bp |
| slope of ours on authors | 1.016 |

Figures: `figures/t6_scatter.png`, `figures/t6_overlay.png`.

## What this decides

Splice offset = **+0.28 bp** added to our 2026 values before they join the authors' history. The z-score is
shift-invariant, so the offset only matters where the two series meet, and that matters more under the weekly
schedule (151-week window) as 2026 data accumulates. Using 0, 0.22 or 0.28 changes z by well under 0.2 at
present; recheck if a signal sits near k = 2.
