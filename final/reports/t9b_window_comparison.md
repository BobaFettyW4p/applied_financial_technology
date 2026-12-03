# T9b · z-window comparison, weekly binary rule (extra; not the frozen rule)

## Short answer

The live portfolio uses a **52-week (1-year) window**. The team chose it after seeing the results, so it is not the rule T8 froze (W = 756 days, 151 weekly samples). On the authors' series it is the weaker of the two in the 2006–2025 test (Sharpe 0.67 vs 0.85, max drawdown -44% vs -23%; the 52-week edge over buy-and-hold is not significant, JK p = 0.34). Unadjusted for the several variants tried. The deck should show the frozen rule as the headline and the 1-year window as a labelled variant.

k = 2.0 for all rows (frozen, not re-tuned); costs 5 bp per unit turnover. `NNw` = z over the trailing NN Wednesday samples. `frozen_daily_756` is T9's weekly binary (z over 756 daily values, sampled each Wednesday).

| Variant | Train Sharpe | Test Sharpe | Test max DD | Test switches | Test JK p vs B&H | Test Sharpe ex-GFC/Covid |
|---|---|---|---|---|---|---|
| buy_and_hold | 0.50 | 0.55 | -54.6% | 0 | 1.000 | 0.81 |
| 52w | 0.39 | 0.67 | -44.0% | 72 | 0.338 | 0.74 |
| 104w | 0.43 | 0.79 | -34.1% | 68 | 0.080 | 0.84 |
| 151w | 0.40 | 0.85 | -23.1% | 70 | 0.035 | 0.86 |
| frozen_daily_756 | 0.44 | 0.84 | -24.0% | 60 | 0.047 | 0.84 |

Numbers: `backtest/window_comparison.json`. Reproduce: `uv run python -m final.backtest.window_comparison`.
