# T11 · Daily run: noise → signal → allocation → NAV → state.json

Code: `final/agent/daily_run.py` and its config `final/agent/daily_run_config.json`. Shared monthly
rule: `build_monthly` and its helpers in `final/backtest/strategy.py`. Output:
`final/agent/state.json`, which the T10 server reads. Noise cache: `final/agent/data/noise_live.csv`.
Tests: `final/tests/test_daily_run.py` (10 pass) and `final/agent/tests/worker.test.js` (19 pass,
1 skipped: the live MCP client test, which needs a running worker).

## Short answer (as of 2026-12-02)

| | Value |
|---|---|
| Current allocation | **100% market, 0% T-bills** (w_market = 1.0) |
| Latest signal | 2026-11-20 (last FedInvest file of November): noise 0.93 bp, z = −1.47, k = 2.0, so the target is the market. It was traded on 2026-11-23 with no change in weight |
| Trades since inception | **None.** The portfolio has held the market every day |
| Return to date, 2026-01-02 → 2026-12-02 | Portfolio **+8.45%** ($1,084,491), market **+8.45%**, T-bills +3.22% |
| Data behind it | 4 of 11 complete months have a FedInvest file (Aug, Sep, Oct, Nov). Jan–Jul have none. December has no file yet |

The portfolio equals the market because the rule never left it. **How far this rests on real
data:** January to August was held at the weight set by the **authors'** 2025-12-31 noise (z = −1.59).
No 2026 noise was observed for those seven months, so the rule had nothing to act on. Only the
four monthly signals from Aug to Nov use our own noise. All four are far from the threshold
(z between −1.67 and −1.40, against k = 2). Even the largest daily value in our data, 2.82 bp on
2026-10-13, would have scored only z ≈ 0.78 against the same 36-month window. "Held the market all
year" is therefore a statement about Aug–Dec plus the 2025 carry-in. For January to July it is the
default, not a decision. If the missing months' files are added, the run restates those months.

## Design change 2026-12-02: weekly schedule, 1-year window (supersedes the monthly section below)

The live rule is now **weekly** (Wednesday close, trade next trading day; `strategy.weekly_signals`), because a month-end sample missed the three-week March 2020 spike (T9). z uses a **52-week window**, k = 2.0 frozen, offset +0.28 bp (T6). The 1-year window was chosen by the team after seeing results, not by the T8 training rule (which froze 756 days): on the authors' 2006-2025 data it gives Sharpe 0.68 against 0.86 for the frozen 151-week window and max drawdown −43.7% against −22.6%. Treat live results as that weaker variant. Coverage depends on the weekly FedInvest files in `data/raw/fedinvest/`.

**Live result with the full weekly files (2026-01-02 → 2026-12-02):** 46 of 47 Wednesdays have a signal (2026-11-11 had no file: bond market holiday). The rule made **two trades**: out to T-bills after the **2026-03-25** signal (noise 2.09 bp, z = 2.21, k = 2) and back into the market after 2026-04-01 (z = 1.24). The market rose about 1.6% over that week, so the round trip cost about that much, plus 5 bp each way. Portfolio **+6.71%** vs market **+8.45%** vs T-bills +3.22%. One false alarm in a year does not say anything about skill either way. It is what a hedge that only works in liquidity crises looks like in a year without one: a spike that reverted. Latest signal 2026-11-25: z = −0.52, holding the market.

## Design change: monthly schedule (superseded)

The brief asked for the weekly T8 schedule. Mid-task the coordinator cut the FedInvest download to
one file per month, so the live rule is now **monthly**, with nothing re-tuned:

- **Signal date:** the last noise observation in each calendar month. For the authors' daily series
  through 2025 this is the month's last trading day. In 2026 it is the date of the month's last
  FedInvest file. For Aug–Nov, where daily files exist, that is the last file: 08-31, 09-30,
  10-30 and 11-20.
- **z:** computed on that monthly series, over the trailing **36 monthly samples** (this stands in
  for T8's W = 756 days), using the sample sd and requiring the full window. Months with no file
  are skipped, not filled. Because of the seven missing months, the window behind the Aug–Nov 2026
  signals reaches back to 2023-04/05.
- **Rule:** T8's frozen k = 2.0: w = 1 if z < k, else 0.
- **Trade:** at the next trading day's close. A month with no file has no signal, so there is no
  rebalance and the previous weight is held.
- **Unchanged:** NAV timing and the 5 bp cost.
- **Config and state:** `schedule`, `window_months` and `k` are in the config. `daily_run` refuses
  any k other than the frozen one. All three are also recorded in `state.json` (`schedule`, `rule`).

Because the schedule is monthly, there are no carried-forward noise days to flag. No noise value is
ever carried or invented. Coverage is reported per month instead (`data_coverage.monthly`): each
month is `file` (with its signal date, noise, z, trade date and source file), `missing` (the month
ended without a file) or `open` (the current month, with no file yet).

The monthly logic lives in `final/backtest/strategy.py`, so the live run and any backtest share
one implementation:

- `monthly_signals(noise_obs, window_months)`: the last observation per month and its z.
- `target_from_z(rule, params, z)`: binary or linear.
- `monthly_schedule(signal_dates, calendar)`: the signal → trade date.
- `build_monthly(rule, params, noise_obs, calendar, window_months)`: the daily `w_market`.
- CLI: `uv run python final/backtest/strategy.py --schedule monthly [--noise f.csv] [--window-months 36] --out DIR`
  writes `weights_{buy_and_hold,binary,linear}_monthly.csv` (`date,signal_date,noise_bp,z,w_market`).

The weekly default and its 44 tests are unchanged and still pass. The agent evaluating the monthly
variant over 1990–2025 can call `build_monthly` with the authors' series and `returns.csv`.

**Timing caveat.** With daily files, "the last file in the month" is only known once the month is
over. A run on 2026-11-21 would have treated 11-20 as November's signal and traded on 11-23. If a
later November file had then arrived, the signal would have moved and the run would restate it.
With one file per month, as T4 now delivers, the file is the signal and this does not arise.

## Design issues from the brief

1. **Splice.** The run uses the authors' series through 2025-12-31 and ours (FedInvest, plus
   `splice.offset_bp`) from 2026-01-02. **There is no overlap yet.** T5's
   `noise_fedinvest.csv` does not exist in this branch, and the only FedInvest files are the 62
   assignment-5 days from 2026, so **no adjustment is applied** (offset_bp = 0.0). The offset is a
   config value T6 can set. When `noise_fedinvest.csv` appears with dates in or before 2025,
   `daily_run` reports the overlap (days, mean and median ours − authors, correlation) in
   `data_coverage.splice`. It never applies the offset itself. One thing to watch: our 2026 levels
   (0.8–1.1 bp, apart from the October spike) are below most of the authors' 2023–2025 window. If
   part of that gap is a method difference and not a real change, z is biased downward and the
   rule is harder to trigger. That is exactly what the offset is meant to correct.
2. **Gaps.** Under the monthly schedule a missing month means no rebalance (see above). Of the 12
   live months: 4 have a file, 7 are missing (Jan–Jul) and 1 is open (Dec). That is 62 daily files
   in total, all from `assignment_5/data/raw/history/`, since `final/data/raw/fedinvest/` is empty.
3. **Rule names.** `state.json` uses `"strategy": "binary"`. The server's `RULES` map in
   `final/agent/src/portfolio.js` now accepts `binary` with T8's semantics: T-bills when z ≥ k,
   so **z == k means T-bills**, as in `strategy.py`'s `z < k`. Each rule also carries its own
   comparison words ("at or above" / "below"). `binary_z` keeps its own convention (z == k means
   the market) for the synthetic stub. A new test checks both boundaries. The server also reads
   `state.schedule`. For `monthly`, `decide_allocation` reports the next signal as the last trading
   day of the next month (marked as an estimate), with the trade on the following trading day.
   `get_signal` dates the current signal by `signal.date` instead of `data_date`.
4. **Schedule and costs.** The cost is 5 bp per unit |Δw| (`cost_bp_per_unit_turnover` in the
   config and in `state.rule`), charged on the pre-cost value at the trade close. `w_market` on day
   d earns day d+1's return: portfolio_d = portfolio_{d−1}·(1 + w_{d−1}·rm_d + (1 − w_{d−1})·rf_d) − cost_d,
   which is T8's `portfolio_returns` timing. The portfolio is funded at inception at the scheduled
   weight with no entry cost (`charge_inception_trade: false`). The market and rf columns are $1M
   buy-and-hold accounts.

## How the run works

Each run recomputes the whole live period from inception. This is cheap: the noise engine runs only
on files not yet in the cache. It also means a late file correctly restates everything after it.

1. **Noise.** For each date, T5's `noise_fedinvest.csv` is used if present. Otherwise the run calls
   `final.noise.noise.compute_noise` on each 2026 price file in `final/data/raw/fedinvest/`, then
   in `assignment_5/data/raw/history/` (the first directory wins on a duplicate date). Results are
   cached in `final/agent/data/noise_live.csv`. Our value for 2026-11-09 (1.0537 bp) matches T2's
   `noise_day_2026-11-09.json` exactly.
2. **Splice and signal.** The spliced observations go to `strategy.build_monthly("binary", {"k": 2.0}, obs, calendar, 36)`.
   The calendar is `returns.csv` (VTI/DTB3 after French's last date). `data_date` is the last return
   date, currently 2026-12-02.
3. **NAV and trades.** These follow the formula above. `trades` lists only actual weight changes
   (none so far). `last_rebalance` is the latest monthly trade date (2026-11-23), whether or not
   the weight changed.
4. **Writing state.json.** The run writes the PLAN.md keys plus `schedule`, `rule`, `performance`,
   `data_coverage` and a plain-text `note` on coverage. `signal_history` has one row per monthly
   signal from 2025-12-31 (the one that set the inception weight). The file is rewritten only when
   its content changes. A second run with the same inputs on the same day is byte-for-byte a no-op.
   A default-mode run prints how many days were added and how many were restated.

## Running it daily

From the repo root:

```sh
uv run python final/agent/daily_run.py --backfill 2026-01-02   # rebuild from inception (ignores the old state)
uv run python final/agent/daily_run.py                         # daily: pick up new returns / price files
uv run python final/agent/daily_run.py --upload local          # ...then upload state.json to local R2
```

Each day:

1. Refresh `returns.csv` (T7's `fetch_returns.py`).
2. Drop the new month's FedInvest file into `final/data/raw/fedinvest/`, or update
   `noise_fedinvest.csv`.
3. Run the default mode. `--as-of` overrides the run date stamped in the state, and
   `--recompute-noise` ignores the cache.
4. Upload `state.json` to R2. `--upload remote` calls `scripts/upload_state.mjs --remote`. It needs
   the Cloudflare account owner and was not run here.

## Tests

- `uv run --with pytest pytest final/tests/test_daily_run.py`: **10 passed.**
  - Synthetic tests of the monthly rule: the signal is the month's last observation; the z window
    is correct; z == k gives T-bills; the trade is on the next day; a missing month holds the
    weight; there is no look-ahead.
  - The live run's weights and z equal what `strategy.py --schedule monthly` writes when given the
    same spliced noise CSV, on every overlapping day. Through 2025 the spliced signals equal the
    authors-only ones.
  - NAV is recomputed independently from `signal_history` and `returns.csv` with a plain loop: the
    final portfolio, market and rf values match to the cent, as do the weight and the trade count.
  - The committed `state.json` equals a fresh build.
  - A second run is a no-op: the bytes are identical and 0 rows are added or restated.
- `uv run --with pytest pytest final/tests/test_strategy.py`: 44 passed (the weekly code is unchanged).
- `cd final/agent && npm ci && npm test`: **19 passed, 1 skipped.**
  - The existing stub tests still pass.
  - New: the `binary` rule matches T8, including the z == k boundary.
  - New: the real `state.json` validates and every tool answers on it. Each signal's `w_target`
    follows the rule, trades fall on signal trade dates, and the return to date matches
    `performance`.
