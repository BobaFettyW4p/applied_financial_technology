# T9 · Evaluation: risk-adjusted performance, significance, transaction costs

Code: `final/backtest/evaluate.py`. Output: `final/backtest/results.json` (every number below), figures `final/figures/t9_*.png`. Tests: `final/tests/test_evaluate.py`.
Reproduce: `uv run python final/backtest/evaluate.py` (a few seconds; the bootstrap uses a fixed seed).

Frozen rules from T8 (not re-chosen here): binary {'k': 2.0, 'W': 756}, linear {'k1': 1.5, 'k2': 3.0, 'W': 252}, change {'W': 756}. Monthly variant (T11's `build_monthly`, same frozen k, z over 36 month-end samples, trade at the next trading day's close): binary {'k': 2.0, 'window_months': 36}, linear {'k1': 1.5, 'k2': 3.0, 'window_months': 36}. There is no monthly `change` rule: `build_monthly` supports only the z-based rules. The monthly linear rule uses 36 months in place of its weekly W = 252 days.

## Verdict (plain English)

**Do we beat the market on a risk-adjusted basis?** Over 2006–2025, yes on paper. The binary rule earned a Sharpe of 0.85 against 0.55 for buy and hold, with a CAPM alpha of 6.41% a year (NW t = 3.10) and a max drawdown of -23.6% against -54.6%. The linear and change rules also beat buy and hold, by less. But:

- **Only the weekly binary rule is (barely) significant, and only nominally.** Its Jobson–Korkie–Memmel p-value is 0.040, the block-bootstrap 95% CI for the Sharpe difference is [0.05, 0.56] (bootstrap p = 0.022) and its alpha has NW t = 3.10. With three weekly rules tested, a Bonferroni adjustment puts the JK p at 0.12 (0.20 counting the two monthly variants too). Linear (JK p 0.46) and change (JK p 0.27) are not significant.
- **The edge rests on two episodes.** Hold the market through Sep 2008–Feb 2009 and Mar–Apr 2020 and the test Sharpes fall to 0.56 (binary), 0.49 (linear) and 0.50 (change), against 0.55 for buy and hold, and binary's JK p-value rises to 0.86. Outside those two crises the rules at best match the market. Removing Sep 2008–Feb 2009 alone takes binary to 0.64 (p 0.39).
- **It lost in training.** On 1990–2005 every rule trailed buy and hold (binary 0.45 vs 0.50), and none of the 21 grid settings beat it. Across the grid, train and test Sharpes are negatively rank-correlated (Spearman -0.52), so the in-sample choice told us little about out-of-sample results.
- **The monthly schedule (the one the live portfolio runs) rests on one episode, not two.** Binary monthly has a test Sharpe of 0.78 (alpha 5.26%, NW t 2.78), JK–Memmel p = 0.060, bootstrap 95% CI [0.01, 0.50], bootstrap p = 0.063: not significant at 5%. It never left the market in 2020: the noise spike started and ended inside March, so the month-end samples (Feb 28, z = 0.96; Mar 31, z = 1.44, after the Fed's Treasury purchases had pulled noise back down) both missed it, and its max drawdown is -34.2%. All of its edge is 2008: it was out from 2008-07-01 to 2009-03-02 (market -44.0% over that stretch), re-entering a week before the 2009-03-09 bottom. Hold the market over Sep 2008–Feb 2009 and its Sharpe is 0.57 (p 0.77). In training it was worse than weekly (Sharpe 0.39, against 0.45 weekly and 0.50 for buy and hold). Monthly linear does better than weekly linear in the test (0.72, JK p 0.09) for the same reason: it was out for most of Dec 2007–Mar 2009. Without that, it scores 0.56.

**Do transaction fees hurt too much?** No, not at realistic costs. The rules trade rarely (binary: 60 switches in 20 years, turnover 3.0× a year), so at 5 bp per unit traded the binary test Sharpe only falls from 0.85 to 0.84. The test break-even costs (where the rule's Sharpe falls to buy and hold's) are 150.1 bp for binary, 38.9 bp for linear and 64.7 bp for change, all far above the 1–5 bp it costs to switch a broad ETF into a T-bill ETF. The monthly schedule trades even less (16 switches, turnover 0.8× a year; Sharpe 0.78 → 0.78 at 5 bp; break-even 454.0 bp). Costs are not the problem; the problem is that the gross edge is thin evidence.

Bottom line: the weekly signal behaved like a crisis hedge that worked twice (2008, 2020), cheaply. The monthly version, which is what the live portfolio runs, caught only 2008 and missed the 2020 crash entirely, because a month-end sample cannot see a spike that lasts three weeks. This is consistent with the Hu–Pan–Wang liquidity story, but with one or two events and a negative training record we can't distinguish skill from luck, and we would not claim either version beats the market.

## Weekly vs monthly schedule (test period 2006–2025)

| Rule | Schedule | Sharpe | Sharpe 5 bp | Alpha (NW t) | Max DD | % in mkt | Switches | Turnover/yr | JK p | Bootstrap 95% CI | Bootstrap p | Break-even | Sharpe ex-2008 | Sharpe ex-2008 & 2020 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| buy and hold | - | 0.55 | 0.55 | - | -54.6% | 100.0% | 0 | 0 | - | - | - | - | 0.55 | 0.55 |
| binary | weekly | 0.85 | 0.84 | 6.41% (3.10) | -23.6% | 88.2% | 60 | 3.01 | 0.040 | [0.05, 0.56] | 0.022 | 150.1 bp | 0.64 | 0.56 |
| binary | monthly | 0.78 | 0.78 | 5.26% (2.78) | -34.2% | 89.8% | 16 | 0.80 | 0.060 | [0.01, 0.50] | 0.063 | 454.0 bp | 0.57 | 0.57 |
| linear | weekly | 0.63 | 0.62 | 2.21% (1.46) | -44.1% | 93.1% | 197 | 3.22 | 0.460 | [-0.09, 0.25] | 0.401 | 38.9 bp | 0.51 | 0.49 |
| linear | monthly | 0.72 | 0.72 | 3.85% (2.48) | -34.2% | 91.5% | 49 | 0.88 | 0.086 | [0.00, 0.38] | 0.072 | 321.5 bp | 0.56 | 0.56 |
| change | weekly | 0.67 | 0.66 | 3.25% (1.74) | -32.7% | 93.9% | 64 | 3.21 | 0.269 | [-0.08, 0.36] | 0.294 | 64.7 bp | 0.51 | 0.50 |
| change | monthly | not available (`build_monthly` has no `change` rule) | | | | | | | | | | | | | | |

"ex-2008" holds the market over 2008-09-01 → 2009-02-28; "ex-2008 & 2020" also over 2020-03-01 → 2020-04-30 (crisis exclusion, below).

### Exit and re-entry around the two crises

Dates are trade dates (the weight changes at that day's close). Market drawdown is the market's decline from its running peak at that close. "Market while out" is the market return from the exit close to the re-entry close, i.e. what the rule avoided (negative) or missed (positive). Only spells that overlap Sep 2008–Mar 2009 or Feb–Apr 2020 are shown. Market bottoms: 2009-03-09 (drawdown -54.6%) and 2020-03-23 (-34.2%).

| Crisis | Rule | Schedule | Exit | Mkt DD at exit | Re-entry | Mkt DD at re-entry | Market while out | Exit vs bottom | Re-entry vs bottom |
|---|---|---|---|---|---|---|---|---|---|
| gfc_2008 | binary | weekly | 2008-08-21 | -15.8% | 2008-09-11 | -17.7% | -2.2% | before | before |
| gfc_2008 | binary | weekly | 2008-09-18 | -20.1% | 2009-02-19 | -47.8% | -34.7% | before | before |
| gfc_2008 | binary | monthly | 2008-07-01 | -16.0% | 2009-03-02 | -52.9% | -44.0% | before | before |
| gfc_2008 | linear | weekly | 2008-08-28 | -14.2% | 2008-09-04 | -18.2% | -4.7% | before | before |
| gfc_2008 | linear | weekly | 2008-09-18 | -20.1% | 2009-01-08 | -39.4% | -24.2% | before | before |
| gfc_2008 | linear | monthly | 2007-12-03 | -5.7% | 2009-04-01 | -45.3% | -41.9% | before | after |
| gfc_2008 | change | weekly | 2008-09-18 | -20.1% | 2008-11-20 | -50.8% | -38.4% | before | before |
| covid_2020 | binary | weekly | 2020-03-05 | -11.0% | 2020-04-02 | -26.1% | -17.0% | before | after |
| covid_2020 | binary | monthly | no exit | | | | | | |
| covid_2020 | linear | weekly | 2020-03-05 | -11.0% | 2020-04-02 | -26.1% | -17.0% | before | after |
| covid_2020 | linear | monthly | no exit | | | | | | |
| covid_2020 | change | weekly | 2020-03-12 | -27.5% | 2020-04-02 | -26.1% | 2.0% | before | after |

What the month-end schedule does:

- **2020: no exit at all.** Daily noise crossed the weekly trigger in early March, peaked at 4.43 bp on 2020-03-18 and was back to 1.98 bp by 2020-03-31. The February and March month-end samples gave z = 0.96 and 1.44, below k = 2. So the monthly rule neither exited before the 2020-03-23 bottom nor after it. It simply held the market through the −34% drawdown. A month-end exit *after* the bottom never happened here, but only because the spike had already faded by Mar 31.
- **2008–09: an earlier exit and a lucky re-entry.** Month-end noise had been elevated since late 2007 (z > 2 at most month-ends from Nov 2007 on). The monthly rule was out Dec 2007–May 2008 and again from 2008-07-01, eleven weeks before the weekly rule, until 2009-03-02, when the February month-end z dropped to 1.75. That re-entry came five trading days before the 2009-03-09 bottom, at a market drawdown of −53%. The weekly rule re-entered on 2009-02-19, also before the bottom.
- Neither schedule exited after a market bottom in these two episodes. The monthly schedule's risk is missing a short crisis completely, not exiting late.

## Test period (2006-01-01 → 2025-12-31)

Gross (0 bp):

| Strategy | Ann. return | Vol | Sharpe | Sortino | Max DD | Calmar | Alpha (ann.) | NW t | Beta | % in mkt | Switches | Turnover/yr |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| buy and hold | 11.2% | 19.7% | 0.55 | 0.77 | -54.6% | 0.20 | -0.00% | n/a | 1.00 | 100.0% | 0 | 0.00 |
| binary weekly | 14.7% | 15.7% | 0.85 | 1.21 | -23.6% | 0.62 | 6.41% | 3.10 | 0.63 | 88.2% | 60 | 3.01 |
| linear weekly | 11.4% | 16.8% | 0.63 | 0.88 | -44.1% | 0.26 | 2.21% | 1.46 | 0.76 | 93.1% | 197 | 3.22 |
| change weekly | 12.6% | 17.4% | 0.67 | 0.94 | -32.7% | 0.38 | 3.25% | 1.74 | 0.78 | 93.9% | 64 | 3.21 |
| binary monthly | 14.3% | 16.8% | 0.78 | 1.10 | -34.2% | 0.42 | 5.26% | 2.78 | 0.72 | 89.8% | 16 | 0.80 |
| linear monthly | 13.2% | 16.8% | 0.72 | 1.02 | -34.2% | 0.39 | 3.85% | 2.48 | 0.77 | 91.5% | 49 | 0.88 |

Net of 5 bp per unit of |Δw|:

| Strategy | Ann. return | Vol | Sharpe | Sortino | Max DD | Calmar | Alpha (ann.) | NW t | Beta | % in mkt | Switches | Turnover/yr |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| buy and hold | 11.2% | 19.7% | 0.55 | 0.77 | -54.6% | 0.20 | -0.00% | n/a | 1.00 | 100.0% | 0 | 0.00 |
| binary weekly | 14.5% | 15.7% | 0.84 | 1.19 | -24.0% | 0.60 | 6.26% | 3.03 | 0.63 | 88.2% | 60 | 3.01 |
| linear weekly | 11.2% | 16.8% | 0.62 | 0.86 | -44.4% | 0.25 | 2.05% | 1.35 | 0.76 | 93.1% | 197 | 3.22 |
| change weekly | 12.4% | 17.4% | 0.66 | 0.93 | -33.1% | 0.37 | 3.09% | 1.66 | 0.78 | 93.9% | 64 | 3.21 |
| binary monthly | 14.2% | 16.8% | 0.78 | 1.10 | -34.2% | 0.42 | 5.22% | 2.76 | 0.72 | 89.8% | 16 | 0.80 |
| linear monthly | 13.2% | 16.8% | 0.72 | 1.01 | -34.2% | 0.39 | 3.81% | 2.45 | 0.77 | 91.5% | 49 | 0.88 |

## Training period (1990-02-02 → 2005-12-31)

Gross (0 bp):

| Strategy | Ann. return | Vol | Sharpe | Sortino | Max DD | Calmar | Alpha (ann.) | NW t | Beta | % in mkt | Switches | Turnover/yr |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| buy and hold | 11.1% | 15.9% | 0.50 | 0.71 | -49.2% | 0.23 | -0.00% | n/a | 1.00 | 100.0% | 0 | 0.00 |
| binary weekly | 10.0% | 15.3% | 0.45 | 0.63 | -49.2% | 0.20 | -0.54% | -0.50 | 0.93 | 95.6% | 16 | 1.00 |
| linear weekly | 9.9% | 15.5% | 0.43 | 0.61 | -49.3% | 0.20 | -0.89% | -1.27 | 0.96 | 97.0% | 71 | 1.87 |
| change weekly | 10.1% | 15.4% | 0.45 | 0.64 | -47.8% | 0.21 | -0.52% | -0.47 | 0.94 | 96.1% | 40 | 2.51 |
| binary monthly | 9.1% | 15.2% | 0.39 | 0.55 | -49.2% | 0.18 | -1.32% | -1.24 | 0.92 | 95.2% | 6 | 0.38 |
| linear monthly | 9.8% | 15.3% | 0.43 | 0.62 | -49.2% | 0.20 | -0.82% | -1.12 | 0.94 | 97.0% | 17 | 0.33 |

## Full period (1990-02-02 → 2025-12-31)

Gross (0 bp):

| Strategy | Ann. return | Vol | Sharpe | Sortino | Max DD | Calmar | Alpha (ann.) | NW t | Beta | % in mkt | Switches | Turnover/yr |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| buy and hold | 11.1% | 18.1% | 0.53 | 0.74 | -54.6% | 0.20 | -0.00% | n/a | 1.00 | 100.0% | 0 | 0.00 |
| binary weekly | 12.6% | 15.5% | 0.67 | 0.95 | -49.2% | 0.26 | 3.40% | 2.52 | 0.73 | 91.5% | 76 | 2.12 |
| linear weekly | 10.7% | 16.2% | 0.54 | 0.77 | -49.3% | 0.22 | 0.88% | 0.92 | 0.83 | 94.8% | 268 | 2.62 |
| change weekly | 11.5% | 16.5% | 0.58 | 0.82 | -47.8% | 0.24 | 1.62% | 1.36 | 0.83 | 94.9% | 104 | 2.90 |
| binary monthly | 11.9% | 16.1% | 0.62 | 0.87 | -49.2% | 0.24 | 2.39% | 1.97 | 0.79 | 92.2% | 22 | 0.61 |
| linear monthly | 11.7% | 16.2% | 0.60 | 0.85 | -49.2% | 0.24 | 1.83% | 1.87 | 0.83 | 93.9% | 66 | 0.64 |

Definitions: annual return is the CAGR; vol is the annualized daily sd; Sharpe and Sortino use daily excess returns over rf (Sortino's downside deviation is the root mean square of negative excess returns); Calmar = CAGR / |max DD|; alpha and beta come from an OLS of daily excess returns on market excess returns, alpha × 252, Newey–West t with floor(4(T/100)^(2/9)) lags; % in market is the mean weight; switches count days the weight changed; turnover is Σ|Δw| per year.

## Significance (test period vs buy and hold)

| Rule | Cost | Sharpe diff | JK–Memmel z | p (2-sided) | Bootstrap 95% CI | Bootstrap p | Alpha (ann.) | Alpha NW t |
|---|---|---|---|---|---|---|---|---|
| binary | 0 bp | 0.30 | 2.06 | 0.040 | [0.05, 0.56] | 0.022 | 6.41% | 3.10 |
| binary | 5 bp | 0.29 | 1.99 | 0.047 | [0.04, 0.55] | 0.027 | 6.26% | 3.03 |
| linear | 0 bp | 0.07 | 0.74 | 0.460 | [-0.09, 0.25] | 0.401 | 2.21% | 1.46 |
| linear | 5 bp | 0.07 | 0.64 | 0.520 | [-0.10, 0.24] | 0.463 | 2.05% | 1.35 |
| change | 0 bp | 0.12 | 1.11 | 0.269 | [-0.08, 0.36] | 0.294 | 3.25% | 1.74 |
| change | 5 bp | 0.11 | 1.02 | 0.307 | [-0.09, 0.35] | 0.339 | 3.09% | 1.66 |
| binary_monthly | 0 bp | 0.23 | 1.88 | 0.060 | [0.01, 0.50] | 0.063 | 5.26% | 2.78 |
| binary_monthly | 5 bp | 0.23 | 1.86 | 0.063 | [0.01, 0.50] | 0.066 | 5.22% | 2.76 |
| linear_monthly | 0 bp | 0.17 | 1.72 | 0.086 | [0.00, 0.38] | 0.072 | 3.85% | 2.48 |
| linear_monthly | 5 bp | 0.17 | 1.69 | 0.091 | [-0.00, 0.38] | 0.076 | 3.81% | 2.45 |

- Jobson–Korkie with Memmel's (2003) correction, on daily excess returns. It assumes iid normal returns; daily returns are fat-tailed and volatility clusters, so treat it as a rough guide. (The task brief pointed to `assignment_4/sharpe_difference_test.py`, which isn't in the repo, so the test is reimplemented in `evaluate.py`.)
- Stationary (Politis–Romano) bootstrap, paired days, mean block 20 days, 5,000 reps, seed 20261202. CI is the percentile interval of the annualized Sharpe difference; p is the share of recentred draws at least as far from zero as the observed difference.
- Buy and hold against itself gives a difference of exactly 0, z = 0, p = 1 (checked in the tests).
- These p-values are for one pre-registered rule each. With three rules (and 21 grid points behind them), a multiple-testing adjustment would only weaken them.

## Transaction costs

Test period, cost charged per unit of |Δw| on the trade day.

| Rule | Cost (bp) | Ann. return | Sharpe | Alpha (ann.) | Alpha NW t | Sum of costs, 20 y |
|---|---|---|---|---|---|---|
| buy and hold | 0 | 11.17% | 0.550 | -0.00% | n/a | 0.00% |
| binary weekly | 0 | 14.68% | 0.846 | 6.41% | 3.10 | 0.00% |
| binary weekly | 1 | 14.64% | 0.844 | 6.38% | 3.09 | 0.60% |
| binary weekly | 5 | 14.51% | 0.836 | 6.26% | 3.03 | 3.00% |
| binary weekly | 10 | 14.34% | 0.827 | 6.11% | 2.96 | 6.00% |
| binary weekly | 20 | 13.99% | 0.807 | 5.81% | 2.81 | 12.00% |
| linear weekly | 0 | 11.38% | 0.625 | 2.21% | 1.46 | 0.00% |
| linear weekly | 1 | 11.34% | 0.623 | 2.18% | 1.44 | 0.64% |
| linear weekly | 5 | 11.20% | 0.616 | 2.05% | 1.35 | 3.21% |
| linear weekly | 10 | 11.02% | 0.606 | 1.89% | 1.24 | 6.43% |
| linear weekly | 20 | 10.66% | 0.587 | 1.56% | 1.03 | 12.85% |
| change weekly | 0 | 12.56% | 0.671 | 3.25% | 1.74 | 0.00% |
| change weekly | 1 | 12.52% | 0.670 | 3.21% | 1.73 | 0.64% |
| change weekly | 5 | 12.38% | 0.662 | 3.09% | 1.66 | 3.20% |
| change weekly | 10 | 12.19% | 0.653 | 2.92% | 1.57 | 6.40% |
| change weekly | 20 | 11.83% | 0.634 | 2.60% | 1.40 | 12.80% |
| binary monthly | 0 | 14.29% | 0.781 | 5.26% | 2.78 | 0.00% |
| binary monthly | 1 | 14.28% | 0.781 | 5.25% | 2.78 | 0.16% |
| binary monthly | 5 | 14.25% | 0.779 | 5.22% | 2.76 | 0.80% |
| binary monthly | 10 | 14.20% | 0.777 | 5.18% | 2.74 | 1.60% |
| binary monthly | 20 | 14.11% | 0.772 | 5.10% | 2.70 | 3.20% |
| linear monthly | 0 | 13.23% | 0.723 | 3.85% | 2.48 | 0.00% |
| linear monthly | 1 | 13.22% | 0.723 | 3.84% | 2.47 | 0.18% |
| linear monthly | 5 | 13.18% | 0.721 | 3.81% | 2.45 | 0.88% |
| linear monthly | 10 | 13.13% | 0.718 | 3.76% | 2.42 | 1.76% |
| linear monthly | 20 | 13.03% | 0.713 | 3.68% | 2.37 | 3.52% |

Break-even cost (bp per unit traded) at which the rule's Sharpe equals buy and hold's:

| Rule | Train | Test | Full |
|---|---|---|---|
| binary | none (loses gross) | 150.1 bp | 103.0 bp |
| linear | none (loses gross) | 38.9 bp | 10.1 bp |
| change | none (loses gross) | 64.7 bp | 29.3 bp |
| binary_monthly | none (loses gross) | 454.0 bp | 228.7 bp |
| linear_monthly | none (loses gross) | 321.5 bp | 186.8 bp |

Realistic costs: switching a broad US equity ETF (e.g. VTI, SPY) into a T-bill ETF (e.g. BIL, SGOV) costs about half the bid–ask spread on each leg (around 0.3–1 bp each for these funds in normal markets) plus a little market impact for a small account, so roughly 1–5 bp per unit of weight moved, with commissions at zero at most US brokers. Spreads widen in a crisis, which is exactly when these rules trade, so the 5–10 bp rows are the cautious case. All of them are far below the break-evens.

![Net Sharpe vs cost](../figures/t9_sharpe_vs_cost.png)

## Robustness

### (a) Excluding crises (w forced to 1 over the window)

Gross Sharpe; rows are scenarios, columns strategies. The JK–Memmel p is for the rule vs (unmodified) buy and hold. Forcing w = 1 changes only the rules, since buy and hold is already fully invested.

| Scenario | Period | buy and hold | binary weekly | linear weekly | change weekly | binary monthly | linear monthly | JK p (binary weekly) | JK p (binary monthly) |
|---|---|---|---|---|---|---|---|---|---|
| none | test | 0.55 | 0.85 | 0.63 | 0.67 | 0.78 | 0.72 | 0.040 | 0.060 |
| none | train | 0.50 | 0.45 | 0.43 | 0.45 | 0.39 | 0.43 |  |  |
| none | full | 0.53 | 0.67 | 0.54 | 0.58 | 0.62 | 0.60 |  |  |
| gfc_2008 | test | 0.55 | 0.64 | 0.51 | 0.51 | 0.57 | 0.56 | 0.388 | 0.770 |
| gfc_2008 | full | 0.53 | 0.56 | 0.48 | 0.48 | 0.50 | 0.51 |  |  |
| covid_2020 | test | 0.55 | 0.75 | 0.60 | 0.66 | 0.78 | 0.72 | 0.113 | 0.060 |
| covid_2020 | full | 0.53 | 0.62 | 0.53 | 0.57 | 0.62 | 0.60 |  |  |
| gfc_2008+covid_2020 | test | 0.55 | 0.56 | 0.49 | 0.50 | 0.57 | 0.56 | 0.859 | 0.770 |
| gfc_2008+covid_2020 | full | 0.53 | 0.51 | 0.47 | 0.48 | 0.50 | 0.51 |  |  |
| ltcm_1998 | train | 0.50 | 0.46 | 0.47 | 0.49 | 0.42 | 0.45 |  |  |
| ltcm_1998 | full | 0.53 | 0.68 | 0.56 | 0.59 | 0.63 | 0.61 |  |  |

Oct 1987 is not in any scored period (scoring starts 1990-02-02) and every rule is in warm-up then (minimum weight in Oct 1987: buy_and_hold 1, binary 1, linear 1, change 1, binary_monthly 1, linear_monthly 1), so it has no effect. Windows: oct_1987 1987-10-01→1987-10-31; ltcm_1998 1998-08-01→1998-10-31; gfc_2008 2008-09-01→2009-02-28; covid_2020 2020-03-01→2020-04-30.

### (b) The training grid, out of sample

All 21 settings, scored gross on train and test without re-choosing. Buy and hold: train 0.498, test 0.550.

| Rule | Params | Train Sharpe | Test Sharpe | Test Sharpe (5 bp) | Full Sharpe | Test ex-crises |
|---|---|---|---|---|---|---|
| binary | k=0.5, W=252 | 0.193 | 0.793 | 0.771 | 0.525 | 0.447 |
| binary | k=1, W=252 | 0.359 | 0.805 | 0.783 | 0.607 | 0.530 |
| binary | k=1.5, W=252 | 0.422 | 0.705 | 0.687 | 0.582 | 0.489 |
| binary | k=2, W=252 | 0.408 | 0.624 | 0.614 | 0.532 | 0.502 |
| binary | k=2.5, W=252 | 0.409 | 0.555 | 0.548 | 0.494 | 0.501 |
| linear | k1=0.5, k2=1.5, W=252 | 0.373 | 0.804 | 0.783 | 0.613 | 0.512 |
| linear | k1=1, k2=2, W=252 | 0.426 | 0.725 | 0.707 | 0.594 | 0.500 |
| linear | k1=1, k2=2.5, W=252 | 0.428 | 0.695 | 0.680 | 0.579 | 0.504 |
| linear | k1=1.5, k2=3, W=252 **(chosen)** | 0.433 | 0.625 | 0.616 | 0.543 | 0.494 |
| change | W=252 | 0.419 | 0.624 | 0.613 | 0.539 | 0.517 |
| binary | k=0.5, W=756 | 0.393 | 0.779 | 0.759 | 0.601 | 0.434 |
| binary | k=1, W=756 | 0.326 | 0.803 | 0.790 | 0.588 | 0.474 |
| binary | k=1.5, W=756 | 0.344 | 0.907 | 0.898 | 0.655 | 0.570 |
| binary | k=2, W=756 **(chosen)** | 0.445 | 0.846 | 0.836 | 0.670 | 0.563 |
| binary | k=2.5, W=756 | 0.441 | 0.723 | 0.716 | 0.602 | 0.576 |
| linear | k1=0.5, k2=1.5, W=756 | 0.333 | 0.839 | 0.824 | 0.609 | 0.495 |
| linear | k1=1, k2=2, W=756 | 0.352 | 0.887 | 0.876 | 0.647 | 0.555 |
| linear | k1=1, k2=2.5, W=756 | 0.390 | 0.854 | 0.844 | 0.647 | 0.561 |
| linear | k1=1.5, k2=3, W=756 | 0.425 | 0.793 | 0.785 | 0.632 | 0.573 |
| change | W=756 **(chosen)** | 0.451 | 0.671 | 0.662 | 0.579 | 0.501 |

- Beat buy and hold in training: 0 of 21. In the test: 20 of 21 gross, 19 of 21 at 5 bp.
- Test Sharpe range across the grid: 0.56 to 0.91 (median 0.79). Spearman rank correlation of train and test Sharpe: -0.52.
- Holding the market through Sep 2008–Feb 2009 and Mar–Apr 2020, 6 of 21 settings still beat buy and hold in the test (median Sharpe 0.50 vs 0.55); see the last column.
- Reading: the sign of the result depends on the period, not on the grid point. In 1990–2005 every setting loses; in 2006–2025 nearly every setting wins, and nearly all of that comes from the two crises. Which setting wins by how much is fragile: the training ranking is negatively related to the test ranking, so where the frozen choices landed (test rank of 21: binary 4, linear 17, change 16) owes nothing to skill in selection.

![Robustness grid](../figures/t9_robustness_grid.png)

### (c) Sharpe by 5-year block (gross; switches in brackets)

| Block | buy and hold | binary weekly | linear weekly | change weekly | binary monthly | linear monthly |
|---|---|---|---|---|---|---|
| 1990-02–1995 | 0.91 | 0.91 (0) | 0.91 (22) | 0.80 (6) | 0.91 (0) | 0.91 (0) |
| 1996–2000 | 0.67 | 0.53 (16) | 0.50 (39) | 0.48 (18) | 0.37 (6) | 0.50 (17) |
| 2001–2005 | 0.07 | 0.07 (0) | 0.07 (10) | 0.20 (16) | 0.07 (0) | 0.07 (0) |
| 2006–2010 | 0.16 | 0.78 (12) | 0.35 (58) | 0.53 (12) | 0.95 (6) | 0.67 (18) |
| 2011–2015 | 0.80 | 0.69 (10) | 0.63 (35) | 0.75 (12) | 0.80 (0) | 0.80 (5) |
| 2016–2020 | 0.82 | 1.20 (10) | 0.96 (38) | 0.89 (14) | 0.80 (4) | 0.80 (8) |
| 2021–2025 | 0.61 | 0.72 (28) | 0.62 (66) | 0.56 (26) | 0.60 (6) | 0.62 (18) |

The weekly binary rule beats buy and hold in 3 of 7 blocks (2006–2010, 2016–2020, 2021–2025), ties in 2 (1990–1995, 2001–2005; it did not trade) and loses in the rest. The two big wins are the blocks containing 2008 and 2020; 2021–2025 is a smaller win.
The monthly binary rule beats buy and hold only in 2006–2010; elsewhere it roughly ties or trails slightly (it rarely trades), and it clearly loses in 1996–2000.

## Figures

![Test equity curves](../figures/t9_equity_test.png)

![Test drawdowns](../figures/t9_drawdowns_test.png)

## Caveats

- Two episodes carry the test result; with n = 2 the significance tests can't rescue it, and the bootstrap (which resamples 20-day blocks) understates how lumpy the evidence is.
- The market proxy is the French value-weighted market (no fees, no tracking error); an ETF would be a few bp a year worse for both legs. The T-bill leg earns the French 1-month bill rate, a little more than a T-bill ETF nets after fees.
- Costs are modeled as linear in |Δw|; no market impact, taxes or borrowing (weights stay in [0, 1]).
