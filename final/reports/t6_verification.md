# T6 · Verification: our FedInvest noise vs the authors' series

## Short answer

**Pass.** On the **1,087 dates** both series have (every Wednesday FedInvest file 2008-09 → 2025-12, plus
the 2025 daily files), the level correlation is **0.991** (bar: 0.8), Spearman 0.93. Spikes land on the same
days: the GFC peak (2008-12-10) and Mar 2020 (2020-03-18) match exactly, Mar 2023 is two days apart
(03-13 vs 03-15). Our series is **lower by about 0.29 bp on average** (median −0.25, −0.23 in calm periods):
our fit uses the buy/sell mid and drops notes/bonds with no mid, which T3 showed moves the level by
0.2–0.4 bp. The slope of ours on the authors' is 1.01, so this is a level shift, not a scale difference.
That shift is the **splice offset**, now **+0.23 bp** (calm-period median) in `agent/daily_run_config.json`.

Caveats:
- Our spikes are somewhat smaller: Mar 2020 peak 3.1 bp vs 4.4 bp, Mar 2023 3.6 vs 4.9. The timing is right and the
  size is about 70–75% of theirs, so a z-score on a 2 bp threshold could cross a little later on our series than on theirs.
- Weekly changes are only moderately correlated (0.50): week-to-week wiggles in calm periods do not match, only
  the large moves do. By year the level correlation ranges from 0.27 (2015) to 1.00 (2009), lowest in calm years
  (2011 0.60, 2015 0.27, 2017 0.64, 2019 0.62) when the series barely moves.
- 2025-04: the authors' peak is 04-30, ours 04-09 (the daily 2025 files are mostly Dec; April has few shared dates).
- 2026-11-20 and 2026-12-02 files were downloaded before FedInvest posted end-of-day prices; `build_series`
  logs 2026-11-20 and 2026-12-02 as unpublished. The 2026-12-02 value used by `daily_run` comes from mid prices.

## Numbers (`data/processed/t6_stats.json`, `uv run python -m final.noise.verify_series`)

| | |
|---|---|
| shared dates | 1,087 (2008-09-03 → 2025-12-31) |
| level corr / Spearman / change corr | 0.991 / 0.925 / 0.500 |
| mean / median difference (ours − authors) | −0.290 / −0.249 bp |
| calm-period (authors below their 75th pct) median diff | −0.232 bp |
| 2023–25 median diff | −0.261 bp |
| slope of ours on authors | 1.011 |

Figures: `figures/t6_scatter.png`, `figures/t6_overlay.png`. (An earlier version of this report used the
228 month-end dates only: corr 0.992, offset +0.28 bp.)

## What this decides

Splice offset = **+0.23 bp** added to our 2026 values before they join the authors' history. The z-score is
shift-invariant, so the offset only matters where the two series meet. Changing it between 0.23 and 0.28
moves the March 2026 z by less than 0.01 to 0.05; no signal in 2026 is within that of the k = 2 threshold except
2026-03-25 (z = 2.21, above it either way).
