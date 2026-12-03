# T8 · Allocation strategy (market vs T-bills) driven by Treasury noise

Code: `final/backtest/strategy.py`. Outputs: `final/backtest/weights_{buy_and_hold,binary,linear,change}.csv`
(`date,noise_bp,z,w_market`, 1987-01-02 to 2025-12-31, the trading calendar of `returns.csv`),
`final/backtest/train_choice.json` (frozen choice + full training grid), figure
`final/figures/t8_equity_preview.png`. Tests: `final/tests/test_strategy.py` (all 55 pass).

Reproduce: `uv run python final/backtest/strategy.py --retrain --preview`.
Later runs without `--retrain` reuse the frozen `train_choice.json`, so a spliced noise series can be
passed with `--noise path.csv` (and `--out dir`) without re-tuning anything.

## Short answer

**On the training sample, the signal doesn't help.** On 1990–2005, none of the 21 grid points beats
buy and hold on Sharpe (best 0.451 vs 0.498 for buy and hold). Every "best" parameter set below
is just the least bad one. It was frozen anyway, as pre-registered.

On the test period (2006–2025), all three frozen rules beat buy and hold before costs (binary: Sharpe
0.85 vs 0.55, max drawdown −24% vs −55%). Almost all of that comes from two episodes: the binary rule
was out of the market from 2008-09-18 to 2009-02-18 (the market fell about 35% over that stretch) and
from 2020-03-05 to 2020-04-01 (about −17%). If we force w = 1 over Sep 2008–Feb 2009 and
late Feb–mid Apr 2020, the test Sharpes drop to 0.56 (binary), 0.50 (change) and 0.49 (linear),
against 0.55 for buy and hold. So this is a crisis hedge that worked twice in 20 years. It doesn't
earn anything in normal times, and it cost money in 1998–99 and 2022–23. Whether the test result is
statistically distinguishable from buy and hold, and whether it survives costs, is left to T9.

## Data and alignment

- Noise: `final/data/processed/noise_authors.csv`. Returns and calendar: `final/data/processed/returns.csv`.
- Noise is as-of joined to the returns calendar: each trading day gets the last noise value dated on
  or before it, never a later one. Calendar days after the last noise date are dropped.
  - 9/11: the market reopened 2001-09-17, but the noise file has no rows until 2001-09-21. So
    2001-09-17..20 carry the 2001-09-10 value (3.14 bp), and the 12.54 bp print arrives on a Friday.
    By the next Wednesday it had already dropped back to 4.05 bp, so no rule traded on 9/11.
  - The two MLK-day values (2021-01-18, 2023-01-16) are not trading days and are never used: the
    next day has its own value.
- Portfolio return on day d+1: `w_d · rm_{d+1} + (1 − w_d) · rf_{d+1}`, gross, no costs.

## Signal and rules (pre-registered)

- `z_t = (noise_t − mean) / sd` over the W trading days ending at t (inclusive). Sample sd,
  min periods = W, W ∈ {252, 756}.
- `binary`: w = 1 if z < k, else 0.
- `linear`: w = 1 for z ≤ k1, 0 for z ≥ k2, linear in between.
- `change`: Δ_t = noise_t − noise_{t−20} (trading days). w = 0 if Δ_t is above the 95th percentile of
  Δ over the W days ending at t, else 1.
- `buy_and_hold`: w = 1.
- Warm-up: until a rule's signal is defined (W days, or 20 + W days for `change`), it holds the market.

## Schedule

The signal is read at Wednesday's close. If Wednesday is closed, it uses the last trading day before it.
The trade happens at the next trading day's close. `w_market` on row d is the weight held over day
d+1, so it steps on trade days and stays flat in between. Examples: Thanksgiving 2025 (signal Wed
11-26, trade Fri 11-28) and the 9/11 week (signal Mon 2001-09-10, trade Mon 2001-09-17).

## Training (1987–2005)

Objective: annualized Sharpe of daily excess returns (portfolio − rf), gross. Every grid point and
buy and hold are scored on the same days. Scoring starts at **1990-02-02**, after the longest
warm-up (`change` with W = 756), so the effective training window is 1990-02-02 to 2005-12-31.
Ties go to the first point in grid order; none occurred. "Trades" counts days on which the weight
changed.

| Rule | W | Params | Sharpe | Ann. return | Vol | Max DD | % in market | Trades |
|---|---|---|---|---|---|---|---|---|
| buy_and_hold | - | - | 0.498 | 11.13% | 15.88% | -49.2% | 100.0% | 0 |
| binary | 252 | k=0.5 | 0.193 | 5.78% | 13.78% | -55.9% | 78.6% | 122 |
| binary | 252 | k=1.0 | 0.359 | 8.44% | 14.74% | -50.3% | 87.6% | 84 |
| binary | 252 | k=1.5 | 0.422 | 9.61% | 15.24% | -49.8% | 93.8% | 44 |
| binary | 252 | k=2.0 | 0.408 | 9.43% | 15.47% | -49.2% | 96.0% | 38 |
| binary | 252 | k=2.5 | 0.409 | 9.51% | 15.69% | -49.2% | 98.2% | 22 |
| linear | 252 | k1=0.5, k2=1.5 | 0.373 | 8.58% | 14.40% | -50.9% | 87.1% | 210 |
| linear | 252 | k1=1.0, k2=2.0 | 0.426 | 9.62% | 15.07% | -50.0% | 93.1% | 131 |
| linear | 252 | k1=1.0, k2=2.5 | 0.428 | 9.69% | 15.18% | -49.8% | 94.4% | 141 |
| **linear** | 252 | k1=1.5, k2=3.0 | **0.433** | 9.86% | 15.48% | -49.3% | 97.0% | 71 |
| change | 252 | - | 0.419 | 9.61% | 15.40% | -49.3% | 94.7% | 58 |
| binary | 756 | k=0.5 | 0.393 | 8.86% | 14.26% | -49.6% | 85.4% | 48 |
| binary | 756 | k=1.0 | 0.326 | 7.93% | 14.80% | -52.9% | 90.3% | 40 |
| binary | 756 | k=1.5 | 0.344 | 8.27% | 15.07% | -53.8% | 93.3% | 26 |
| **binary** | 756 | k=2.0 | **0.445** | 10.02% | 15.32% | -49.2% | 95.6% | 16 |
| binary | 756 | k=2.5 | 0.441 | 10.02% | 15.54% | -49.2% | 97.6% | 12 |
| linear | 756 | k1=0.5, k2=1.5 | 0.333 | 8.01% | 14.64% | -52.8% | 90.0% | 103 |
| linear | 756 | k1=1.0, k2=2.0 | 0.352 | 8.38% | 15.00% | -52.1% | 93.2% | 73 |
| linear | 756 | k1=1.0, k2=2.5 | 0.390 | 9.03% | 15.08% | -49.2% | 94.3% | 87 |
| linear | 756 | k1=1.5, k2=3.0 | 0.425 | 9.68% | 15.32% | -49.2% | 96.5% | 62 |
| **change** | 756 | - | **0.451** | 10.15% | 15.43% | -47.8% | 96.1% | 40 |

What the grid shows: on training data, Sharpe rises almost monotonically as the rule spends more
time in the market. The optimizer is effectively choosing "trade as rarely as possible". The main
training-period exits (LTCM, Sep–Dec 1998, and mid-1999) came just before strong rallies. The choice
of binary (k = 2.0, W = 756) is fragile: k = 1.5 with the same W scores 0.344.

## Frozen choices (`train_choice.json`)

| Rule | Parameters | Train Sharpe |
|---|---|---|
| binary | k = 2.0, W = 756 | 0.445 |
| linear | k1 = 1.5, k2 = 3.0, W = 252 | 0.433 |
| change | W = 756 | 0.451 |

## Preview (gross, 0 cost; not the full evaluation)

Annual return is the CAGR, vol is annualized daily sd, Sharpe uses daily excess returns, and
"% in market" is the mean weight.

| Period | Rule | Ann. return | Vol | Sharpe | Max DD | % in market | Trades |
|---|---|---|---|---|---|---|---|
| train 1990-2005 | buy_and_hold | 11.13% | 15.88% | 0.50 | -49.2% | 100.0% | 0 |
| train 1990-2005 | binary | 10.02% | 15.32% | 0.45 | -49.2% | 95.6% | 16 |
| train 1990-2005 | linear | 9.86% | 15.48% | 0.43 | -49.3% | 97.0% | 71 |
| train 1990-2005 | change | 10.15% | 15.43% | 0.45 | -47.8% | 96.1% | 40 |
| test 2006-2025 | buy_and_hold | 11.17% | 19.74% | 0.55 | -54.6% | 100.0% | 0 |
| test 2006-2025 | binary | 14.68% | 15.66% | 0.85 | -23.6% | 88.2% | 60 |
| test 2006-2025 | linear | 11.38% | 16.82% | 0.63 | -44.1% | 93.1% | 197 |
| test 2006-2025 | change | 12.56% | 17.37% | 0.67 | -32.7% | 93.9% | 64 |

Where the test gains come from (binary rule, out-of-market spells): 2007-11 to 2008-05 (market about
−3%), 2008-09-18 to 2009-02-18 (about −35%), 2020-03-05 to 2020-04-01 (about −17%), plus many
short exits in 2022–23 that roughly netted out. Calendar-year returns: 2008 −2.5% vs −36.5% for
the market, 2009 +47% vs +28% (it re-entered near the low), and 2020 +50% vs +24%. The `change`
rule caught Sep–Nov 2008 (about −38%). In 2020 it exited only on 2020-03-12, after most of the fall,
and stayed out until 2020-04-01, a stretch over which the market rose about 2%.

![Equity curves, log scale, test period shaded](../figures/t8_equity_preview.png)

## The 2024-06-03 spike (4.31 bp, a data error)

It falls on a Monday, so it is never a signal date. Its z (W = 252) is 1.83, which would not trigger
binary k = 2.0 anyway. It still enters later trailing windows. We reran with the spike replaced by
the median of the surrounding two weeks:
- binary and change: weights identical.
- linear (W = 252): 19 days in Jul–Aug 2024 have weights about 0.04 lower, because the spike inflates
  the trailing sd. The test Sharpe moves from 0.6251 to 0.6253, which is negligible.

The same kind of error on a Wednesday would be traded on, though. For the live agent, a sanity filter
on single-day spikes that revert the next day may be worth having, but it is not applied here.

## Tests (`uv run --with pytest pytest final/tests/test_strategy.py`, 55 passed)

- (a) No look-ahead: for 5 configurations × 5 cut dates (including 2008-09-17, 2020-03-11 and
  2024-05-31), replacing all noise after t, by a constant or by large random noise, leaves w on every
  date ≤ t+1 unchanged. The as-of alignment is also checked (9/11 gap, random sample).
- (b) Weights change only on scheduled trade days. The schedule test checks that the signal falls
  on Wednesday or earlier in the week, that the trade is the next trading day, and the Thanksgiving
  and 9/11 cases. The weight on each trade day equals the target read at its signal date.
- (c) buy_and_hold returns equal rm day by day, and so does its cumulative product. A timing test
  confirms that the weight on row d earns day d+1's return.
- (d) z at t matches a manual computation over the W values ending at t, and does not change when
  values outside that window are overwritten. The `change` rule's percentile window is checked the
  same way.
- (e) Schema: columns `date,noise_bp,z,w_market`; dates exactly match the returns calendar from
  1987-01-02 to 2025-12-31; no NaN in noise or w; w in [0, 1] (in {0, 1} for binary and change).
  `train_choice.json` has the full grid, and each choice is the grid maximum.

## Doubts and caveats

- The training evidence is negative, so the positive test result rests on 2008 and 2020. That is
  consistent with the HPW liquidity story, but it is two events. With n = 2 we can't tell skill from luck.
- `z` is undefined (NaN) for the first W − 1 days. Those rows have w = 1 (warm-up), and readers should
  expect NaN `z` in the CSV before about 1988 (W = 252) or about 1990 (W = 756).
- The `z` column in `weights_change.csv` is the W-day z-score, written for reference only. The
  `change` rule itself uses the 20-day change against its trailing percentile.
- Noise and returns are both stamped at close t, and the trade is at close t+1, so there is a full day
  of slack. The rule doesn't assume the noise print is available at the close it is dated.
