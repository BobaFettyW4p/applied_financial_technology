# T5 · Noise series from FedInvest files

## Rerun (one command)

```bash
uv run python -m final.noise.build_series && uv run python -m final.noise.plot_series
```

`build_series` is incremental. It scans `final/data/raw/fedinvest/` first and then
`assignment_5/data/raw/history/`. When both have a file for the same date, the fedinvest one is
used. It reuses each cached `final/data/processed/noise_days/noise_day_YYYY-MM-DD.json` whose
source file (sha256), price field and reference mode haven't changed, and computes only the
rest, in parallel (spawned processes, one per core minus one). It then rewrites:

- `final/data/processed/noise_fedinvest.csv`: the contract columns
  `date,noise_bp,n_fit,n_noise,n_filtered,b0,b1,b2,b3,tau1,tau2,price_field`;
- `final/data/processed/noise_fedinvest_failures.csv`: `date,file,status,reason`.

Useful flags: `--force` (recompute everything), `--start/--end`, `--workers N`,
`--price-field end_of_day`, `--no-reference`, `--allow-unpublished`, and `--folder DIR`
(repeatable, in priority order). Failed days are never cached, so every run checks them again.
A re-downloaded file is picked up automatically because its hash changes.

Tests: `uv run python -m unittest final.tests.test_build_series -v` (4 tests, about 15 s). They
use a tiny synthetic fixture with two folders: one duplicate date, one unpublished file, one
malformed file, one manifest row with no file, and one file with a header, percent rates and
different type labels. The tests cover caching (reuse, source change, `--force`, unpublished
opt-in), dedupe, failure logging and the CSV schema.

## Reference terms: optional

The engine reads reference terms for only two things: the dated date and first coupon of a
note or bond still in its first coupon period, and dropping when-issued rows. I ran all 61
days twice, once with assignment 5's reference dirs and once with `--no-reference`. The
results are **identical**: the maximum difference in noise is 0.0 bp, and N fit and N noise
are the same on every day. So `build_series` does not need any fetching first.

`final/noise/fetch_reference.py` is still there for completeness. It is adapted from
assignment 5's `fetch_history_reference.py` and `fetch_reference_data.py` and uses the same
layout (`additional_terms.json`, `coupon_schedules.json`, `sources.json`, an empty
`auctions.json`) in `final/data/reference/`. `build_series` already passes that dir to
`compute_noise` when it exists. The script:

- fetches terms only, by default. `--schedules` also fetches the coupon schedules, which the
  engine never reads.
- sends one request at a time with a 0.5 s delay, caches results and saves every 25.
- records CUSIPs that TreasuryDirect doesn't know in `not_found.json` and doesn't retry them.
- has `--dry-run` and `--limit`.

For the 62 current files, the dry run finds 367 note and bond CUSIPs and 0 missing (assignment
5's dirs already cover them all), so nothing was fetched into the repo. A live test with 2
requests to a scratch dir worked: it returned the 1996 and 1997 bonds 912810EY0 and EZ7.

## Result: 61 days, 2026-08-24 to 2026-11-19

![noise series](../figures/noise_fedinvest.png)

| | |
|---|---|
| Days in series | 61 of 62 files (every business day in the window, Aug 24 to Nov 19) |
| Mean / median | 1.063 / 1.024 bp |
| Sd | 0.341 bp (0.137 bp without Oct 13–14) |
| Min | 0.767 bp (2026-09-04) |
| Max | 2.824 bp (2026-10-13), then 2.671 bp (2026-10-14) |
| Lag-1 autocorrelation | 0.54 |
| Monthly means | Aug 0.85, Sep 0.95, Oct 1.26, Nov 1.03 bp |
| N fit / N noise / N filtered | 284–290 / 195–198 / 0–3 (mean 2.0) |
| Run time | 2.1 s of CPU per day (1.5 to 3.1 s). 61 days in 16 s wall on 10 cores (0.25 s per day wall). A cached rerun takes under 1 s |

Apart from Oct 13–14, the series is 0.77–1.53 bp. That is the same level as the authors'
late-2025 values (about 0.9–1.3 bp).

**Failures (1):** 2026-11-20 is `unpublished`. End-of-day is 0 for all 402 bills, notes and
bonds, so the file was downloaded before FedInvest posted end-of-day prices. Buy/sell were
present: T2 got 0.933 bp from the mid. You can include it with `--allow-unpublished`, but
those are intraday quotes. Re-download it after the close and it will be picked up.

### Oct 13–14 spikes are fit failures, not market noise (needs T3's attention)

On both days the NSS fit lands at τ1 = 0.0198 / 0.0192, at the lower bound of 1/52, with
b2 = −1 (also at the bound) and a fit RMSE of about 11 bp. The noise-set errors are then
systematic by maturity: about +6.7 bp on average at 7–10y and −1.9 bp at 3–5y. That is curve
misfit, not idiosyncratic noise.

The cause is the short coupon notes and old bonds that have no buy/sell quote. They are
priced at end-of-day, which is quoted in 1/32. For example, 912810EY0 matures 2026-11-15 and
shows a 151 bp yield error. 1/D weighting turns those into large yield-space residuals, and
the fit bends its short end to chase them.

As a check (scratch only, not committed), I dropped notes and bonds that have no buy/sell mid
and reran all days. Oct 13 then falls to 1.21 bp and Oct 14 to 1.10 bp. The whole series
becomes mean 0.99 bp, sd 0.11 bp, max 1.22 bp, with τ1 about 0.33–0.45 every day. The
correlation with the committed series is only 0.54, entirely because of those two days. The
committed series follows the engine as specified. A fit-set price filter (for example,
coupon securities at end-of-day only) is an engine decision for T2/T3. Once one exists,
rerun with `--force`.

## Things to watch when the older files arrive

T4 now downloads **one file per month** (the day of the month varies), not one per business
day. Nothing in the pipeline assumes consecutive days. Each file is an independent job, and
the series is just the dates that exist. Coverage is reported **by calendar month**: the run
log prints the number of days, the number of calendar months with at least one day, the first
and last date, and the number of months in that span with no day at all. There is no check
for missing business days. A manifest row with status `ok` whose file is missing is logged as
`missing`. Rows with `holiday`, `empty` or `error` are not failures.

Downstream, a monthly series has a lag-1 autocorrelation and z-scores on a monthly frequency.
T6 should compare on the matching dates only, and T8's weekly rebalance won't get a new
signal each week.

Parser assumptions (`final/noise/price_files.py`). None of these has been tested on a real
pre-2026 file yet, and each fails loudly rather than guessing silently:

- **Layout:** 8 columns (CUSIP, type, rate, maturity, call date, buy, sell, end-of-day). An
  optional header row is skipped, and extra trailing columns are ignored. Fewer than 8
  columns gives `bad_format`. If old files reorder columns, this check won't catch it, so
  look at the first few results.
- **Type labels** are matched on words, ignoring case. Anything with TIPS, INFLATION or TIIS
  is TIPS. FRN or FLOATING is an FRN. Otherwise BILL, NOTE or BOND map to `MARKET BASED …`.
  Unknown labels are dropped and noted in the day JSON (`build.file_notes`). After the first
  bulk run, check those notes for unknown labels.
- **Rates** are read as decimals. If every non-zero note and bond rate in a file is > 1, the
  file is assumed to quote percent and is divided by 100.
- **Dates** may be `MM/DD/YYYY`, `M/D/YY` or ISO. **Prices** are per 100, and blanks count as 0.
- A non-canonical file is copied in canonical form to a temp file for `compute_noise`, and
  `build.normalized` is set to true. Canonical files are passed through unchanged.
- **"Unpublished"** means no eligible row has an end-of-day price > 0. If old FedInvest files
  never had end-of-day (only buy/sell), every one of them would be marked unpublished. In
  that case run with `--allow-unpublished`, or change the rule. Check the first batch.
- **Callable bonds** (pre-1985 30-year bonds have a call date) are dropped by the engine. In
  the 1980s–90s that removes much of the long end. It doesn't affect the 1–10y noise set
  directly, but it thins out the fit set.

Other points:

- **Reference terms for old CUSIPs.** They aren't needed (see above). If you fetch them, a
  monthly history to the 1990s means roughly 1–2k CUSIPs, which takes about 15–30 min at a
  0.5 s delay. I haven't checked how far back TreasuryDirect's `TA_WS` goes. Misses go to
  `not_found.json` and are harmless.
- **Cache size.** A day JSON with every bond is about 135 KB (compact). That's 8 MB for these
  61 days and about 60 MB for roughly 450 monthly files. If that's too much for git, commit
  only the CSVs and treat `noise_days/` as a rebuildable cache.
- **Run time.** About 2 s of CPU per day, so a few hundred monthly files take under a minute
  on 10 cores. Older days have fewer bonds and should be faster.
- **Fit failures in old data** will probably look like Oct 13–14 here: τ1 at the 1/52 bound
  and a high `fit_rmse_bp_approx` in the day JSON. `n_fit` and `tau1` are in the CSV, so
  T6/T8 can flag them.
- **Settlement calendar.** The engine's Fed holiday list doesn't include one-off closures
  (for example 2001-09-11/12, 2012-10-30 for Sandy, 2018-12-05, 2025-01-09). Settlement on
  those days is off by a day, which is a small accrued-interest effect.

## Files

- `final/noise/price_files.py`: discovery, dedupe, manifest, defensive reader and checks
- `final/noise/build_series.py`: the pipeline (CLI and `build()`)
- `final/noise/fetch_reference.py`: optional TreasuryDirect fetcher
- `final/noise/plot_series.py`: the figure
- `final/tests/test_build_series.py`
- `final/data/processed/noise_fedinvest.csv`, `noise_fedinvest_failures.csv`, `noise_days/*.json`
- `final/figures/noise_fedinvest.png`
