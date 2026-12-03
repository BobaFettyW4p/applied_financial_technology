# T7 · Market and risk-free daily returns: validation

Generated 2026-12-02 18:40 by `final/data/fetch_returns.py`.

Output: `final/data/processed/returns.csv` (`date,rm,rf,source`, simple daily returns in decimals).

## Sources

| Source | Use | Status |
|---|---|---|
| Ken French, Fama/French 3 Factors [Daily] | rm = Mkt-RF + RF, rf = RF (÷100) | cached F-F_Research_Data_Factors_daily_CSV.zip, downloaded 2026-12-02 18:40 |
| yfinance VTI adjusted close | rm after French's last date | cached VTI.csv, downloaded 2026-12-02 18:40 |
| FRED DTB3 | rf after French's last date, (1+y/100)^(1/252)−1, ffilled | cached DTB3.csv, downloaded 2026-12-02 18:40 |

## Coverage

- Date range: 1987-01-02 to 2026-12-02, 10,056 rows.
- Last French date: **2026-09-30**.
- Days from the VTI/DTB3 splice: **44** (2026-10-01 to 2026-12-02).
- Raw DTB3 last observation: 2026-12-01; VTI last close: 2026-12-02.

## Missing trading days

Expected calendar = union of French dates (from 1987-01-02) and VTI dates (the NYSE calendar after 2001-06).
- Expected trading days missing from the output: **0**.
- Output days not in the expected calendar: 0.
- On the overlap, dates in French but not VTI: 0; in VTI but not French: 0.
- Stretches with 2+ consecutive missing weekdays (single-day holidays are not listed): 3.

| Last day before | Next day | Weekdays missing | Note |
|---|---|---|---|
| 2001-09-10 | 2001-09-17 | 4 | 9/11 (closed 9/11-9/14) |
| 2006-12-29 | 2007-01-03 | 2 | Ford national day of mourning |
| 2012-10-26 | 2012-10-31 | 2 | Hurricane Sandy (closed 10/29-10/30) |

## French vs VTI on the overlap

Overlap 2001-06-18 to 2026-09-30, 6,359 days.

| Metric | Value |
|---|---|
| Correlation of daily rm (French vs VTI) | **0.9948** |
| Annualized tracking difference, mean(VTI − French)×252 | **-0.176%** |
| CAGR difference (VTI − French) | -0.163% |
| Annualized tracking error, sd(VTI − French)×√252 | 1.952% |
| Largest absolute daily difference | 2.234% on 2008-09-30 |
| French RF vs DTB3-implied daily rf, annualized mean gap (DTB3 − French) | -0.023% |
| Correlation of French RF and DTB3-implied daily rf | 0.9426 |

Pass: correlation > 0.99 → **yes**.
VTI carries a small expense ratio (0.03% now, higher early on) and tracks CRSP US Total Market rather than the CRSP value-weighted NYSE/AMEX/NASDAQ universe, so a small negative tracking difference is expected. Day-level differences also come from close-price timing (ETF close vs index constituents' closes).

## Annualized mean and volatility by decade

Mean = daily mean × 252, vol = daily sd × √252 (arithmetic).

| Decade | Days | rm mean | rm vol | rf mean | rf vol |
|---|---|---|---|---|---|
| 1980s (1987–1989) | 758 | 16.31% | 19.36% | 6.38% | 0.095% |
| 1990s (1990–1999) | 2,528 | 17.31% | 13.33% | 4.70% | 0.091% |
| 2000s (2000–2009) | 2,515 | 2.09% | 22.30% | 2.72% | 0.133% |
| 2010s (2010–2019) | 2,516 | 13.93% | 15.21% | 0.50% | 0.064% |
| 2020s (2020–2026) | 1,739 | 15.54% | 20.77% | 2.92% | 0.142% |
| Full period | 10,056 | 12.28% | 18.16% | 2.97% | 0.156% |

## Growth of $1

From 1987-01-02 to 2026-12-02:

- Market (rm): **$69.15** (CAGR 11.20%)
- Risk-free (rf): **$3.28** (CAGR 3.02%)

## Sanity checks

- Days with |rm| ≥ 10%: 1987-10-19 (-17.41%), 2008-10-13 (11.36%), 2020-03-16 (-12.00%).
- 1987-10-19 rm: -17.41%.
- Max |rm|: 17.41%; min rf: 0.000000; NaNs: 0.

## Notes and caveats

- French RF is the 1-month T-bill and is rounded to 0.01% per day (so many days show 0.0001 or 0.0000 in low-rate periods); the splice uses the 3-month bill (DTB3), as specified. The two series are compared above.
- DTB3 is a discount-basis yield; it is used as-is in (1 + y/100)^(1/252) − 1 per the spec. rf on day t uses the DTB3 value dated t (forward-filled when FRED has no value).
- VTI returns use yfinance `Adj Close` (dividends and splits). Yahoo can revise adjusted closes; the cached `VTI.csv` fixes the values used here.
- French is updated monthly with a lag, so a `--refresh` run later will move the splice point.
