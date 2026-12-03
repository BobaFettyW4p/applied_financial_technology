# Final project: shared spec for all tasks

The live plan, with every task card, is the Claude Doc "Final Project Plan: Treasury
Noise Signal to Market Timing Agent". This file holds the parts that every task needs
in the repo: the method spec, the file contracts and the decided defaults. When a task
changes a contract, update this file in the same commit.

## Decided defaults (2026-12-02)

| Topic | Decision |
|---|---|
| Agent target | Poppy (Personal Agent Protocol 1.0) service: MCP server plus `/.well-known/poppy.json`, on Cloudflare Workers, same account as assignment 5 |
| FedInvest download | Monthly files back to 2008-05 plus 62 daily Aug–Nov 2026 files from assignment 5. Weekly (Wednesday) files for 2008–2026 are fetched by `final/noise/fetch_fedinvest.py` (changed 2026-12-02: the live portfolio is weekly) |
| Price convention | Mid of FedInvest buy/sell when both are > 0. Notes and bonds with no mid are dropped (`require_mid=True`, default since T3); bills fall back to end-of-day. Record which per bond |
| Rebalance | Backtest on the authors' daily series (T8/T9): weekly, with the signal at Wednesday's close and the trade at the next trading day's close. Live portfolio (T11): **weekly** on Wednesday FedInvest files (changed 2026-12-02 from monthly: a month-end sample missed the 3-week March 2020 spike). z uses a **52-week (1-year) window** on weekly samples with T8's frozen k = 2.0. The 1-year window is a deliberate post-hoc choice by the team, not the frozen W = 756 (151 weeks): on the 2006–2025 backtest it gives Sharpe 0.68 vs 0.86 and max drawdown −43.7% vs −22.6% (buy-and-hold 0.55), so it is weaker than the frozen rule. Splice: authors' series through 2025-12-31, ours + 0.23 bp (T6) from 2026. Shared logic: `strategy.build_monthly`. |
| Live portfolio | Starts 2026-01-02 with $1,000,000 |
| Verification bar | Correlation of levels > 0.8 with the authors' series on overlapping dates, and spikes on the same days |
| Market proxy | Ken French daily Mkt-RF + RF; after French's last date, VTI adjusted closes and FRED DTB3 |
| Costs | 0, 1, 5, 10, 20 bp per unit of weight traded |
| Train / test | Choose parameters on 1987–2005, freeze, test on 2006–2025, then 2026 out of sample |

## Method spec (Hu, Pan & Wang 2013, JF 68(6), Section I)

- Universe: non-callable Treasury bills, notes and bonds. Exclude TIPS, FRNs, and quotes with a
  price ≤ 0 or a negative yield.
- Curve-fit set: remaining maturity from 1 month to 10 years.
- Model: Svensson (NSS) instantaneous forward curve
  `f(m) = b0 + b1·exp(−m/t1) + b2·(m/t1)·exp(−m/t1) + b3·(m/t2)·exp(−m/t2)`,
  with constraints b0 > 0, b0 + b1 > 0, t1 > 0, t2 > 0.
- Fit: minimize `Σ [(P_i(b) − P_i) / D_i]²` (dirty prices, D = Macaulay duration). Use multiple
  (t1, t2) starts and keep the best.
- Noise set: remaining maturity from 1 to 10 years (no bills).
- Noise: `sqrt(mean((y_i − y_i(b))²))` in bp, where y_i is the market YTM and y_i(b) is the YTM
  implied by the fitted curve's model price.
- Filter: drop bonds whose yield error is more than 4 cross-sectional standard deviations from zero
  before the final RMSE.
- Reference: mean 3.61 bp and sd 2.17 bp over 1987–2011; 13.3 bp on 1987-10-19; 12.5 bp on 2001-09-21.
- Answer key: `final/data/raw/Noise_Measure_2025.xlsx`, sheet "Noise Measure", columns `Date`,
  `Noise_bp`, daily 1987-01-02 to 2025-12-31 (other columns are notes; ignore them).

## File contracts

All paths are relative to the repo root. Dates are ISO `YYYY-MM-DD`. Returns are simple daily
returns in decimals.

| File | Writer | Readers | Schema |
|---|---|---|---|
| `final/data/processed/noise_authors.csv` | T1 | T6, T8 | `date,noise_bp` |
| `final/noise/noise.py` → `compute_noise(prices_csv, price_date, reference_dir, price_field="mid", *, <T3 method options>)` | T2, T3 | T5, T11 | returns dict `date, noise_bp, n_fit, n_noise, n_filtered, params{b0,b1,b2,b3,tau1,tau2}, price_field, bonds[]` |
| `final/data/processed/noise_day_YYYY-MM-DD.json` (T2); T5 writes them to `final/data/processed/noise_days/` with an extra `build` key | T2, T5 | T3, T13 | the dict above; each bond has `cusip, type, maturity, years, price_used, market_ytm, model_ytm, error_bp, in_fit, in_noise, filtered` |
| `final/data/raw/fedinvest/securityprice_YYYY-MM-DD.csv` + `manifest.csv` | T4 | T5 | the FedInvest CSV as downloaded; manifest `date,rows,status,note` |
| `final/data/processed/noise_fedinvest.csv` | T5 | T6, T8, T11 | `date,noise_bp,n_fit,n_noise,n_filtered,b0,b1,b2,b3,tau1,tau2,price_field` |
| `final/data/processed/returns.csv` | T7 | T8, T9, T11 | `date,rm,rf,source` |
| `final/backtest/weights_<strategy>.csv` + `train_choice.json` | T8 | T9, T11 | `date,noise_bp,z,w_market` (`w_market` is the weight held over the next day) |
| `final/backtest/results.json` | T9 | T12, T13 | `metrics[period][strategy][cost_bp]` (period: train/test/full; cost_bp: "0","1","5","10","20"), plus `significance_test`, `break_even_cost_bp`, `crisis_exclusion`, `grid`, `blocks_5y` |
| `final/agent/state.json` | T11 (T10 writes a stub) | T10, T12 | see below |
| `final/agent/backtest.json` (optional) | `final/backtest/export_backtest.py` | T10, T12 | `note, rule, start, end, capital, signals[{date,noise_bp,z,w_market}], nav[{date,portfolio,market,rf}], trades[{date,from_w,to_w,cost}]`; BACKTEST (authors' series, frozen weekly binary rule, gross of costs), served only for dates before `inception.date` and always labelled backtest |

`state.json`:

```json
{
  "as_of": "2026-12-01",
  "data_date": "2026-11-30",
  "strategy": "binary_z",
  "inception": {"date": "2026-01-02", "capital": 1000000},
  "w_market": 1.0,
  "last_rebalance": "2026-11-26",
  "signal": {"noise_bp": 1.02, "z": -0.4, "threshold": 1.5},
  "nav": [{"date": "2026-01-02", "portfolio": 1000000, "market": 1000000, "rf": 1000000}],
  "trades": [{"date": "2026-03-12", "from_w": 1.0, "to_w": 0.0, "cost": 500.0}],
  "signal_history": [{"date": "2026-01-02", "noise_bp": 1.95, "z": -0.06}]
}
```

T3 added keyword-only method options to `compute_noise` (defaults = the spec above; see
`final/reports/t3_sensitivity.md`): `require_mid`, `filter_sd`, `refit_after_filter`
(`False`/`True`/`"iterate"`), `include_bills`, `fit_min`, `fit_max`, `weighting`, `model`,
`noise_min`, `noise_max`, `exclude_on_the_run`. The result dict also gains `options`,
`n_refits` and `n_dropped_no_mid`.

`signal_history` (added by T10, optional) is the daily signal since inception, in date order.
The agent's `get_signal(date)` and `decide_allocation(date)` need it for past dates; without it
they answer only for `data_date`. `last_rebalance` is the latest scheduled rebalance date (the
Thursday trade date, or the next trading day), whether or not the weight changed; `trades` lists
only actual weight changes. `cost` is in dollars. An optional `note` is free text (the stub uses
it to say the data is synthetic).

T11 (live, weekly schedule) writes the same keys with these differences: `strategy` is
`"binary"` (T8's rule, w = 1 if z < k else 0, so z == k means T-bills; the server's `binary_z`
holds the market at z == k and is kept only for the stub); a top-level `"schedule": "weekly"`;
`signal` gains `date` (the signal's own date, the month's last FedInvest file, which can be
before `data_date`), `w_target`, `trade_date` and `source`; `signal_history` is one row per
monthly signal (from the December 2025 signal that set the inception weight) with
`date, noise_bp, z, w_target, trade_date, source`; `last_rebalance` is the latest monthly trade
date. Extra keys `rule` (k, window_weeks or window_months, schedule, cost), `performance` and `data_coverage`
(month-by-month: file / missing / open, plus the splice offset and overlap) are informational.

## Repo conventions

- Python: run with `uv run` from the repo root. Dependencies live in the root `pyproject.toml`;
  don't add packages in a task branch without saying so in the task's report.
- Code under `final/<area>/`, tests in `final/tests/`, reports in `final/reports/`, figures in
  `final/figures/`.
- Reuse assignment 5 code by importing it (`assignment_5/scripts/`) or copying it with a note of
  where it came from.
