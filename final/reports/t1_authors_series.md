# T1 · Authors' noise series: load and sanity check

Source: `final/data/raw/Noise_Measure_2025.xlsx`, sheet "Noise Measure" (columns `Date`, `Noise_bp`).
Output: `final/data/processed/noise_authors.csv` (`date,noise_bp`), 9751 rows,
1987-01-02 to 2025-12-31. Built by `final/data/load_authors.py`;
this report and the figure by `final/data/check_authors.py`.

## Loading notes

- Every sheet row loaded: no NaNs, no duplicate dates, no weekend dates, so **no rows were dropped**.
- The `Date` column changes type: real Excel dates up to 2020-12-31, then text `MM/DD/YYYY`
  from 2021-01-04 (1,002 rows). The loader parses both explicitly. A plain `pd.read_excel` +
  `to_datetime` without a format risks day/month swaps, so readers should use the CSV.
- Gap: no rows from 2001-09-11 to 2001-09-20 (8 weekdays). The bond market reopened on
  2001-09-13, so the authors seem to have no usable quotes for those days. 2001 has 242 rows.
- A few dates are US federal holidays when SIFMA recommended a bond-market close, yet carry a
  value: 2021-01-18 and 2023-01-16 (MLK Day). Others (Veterans Day, Dec-31 observed,
  2021-06-18) were normal trading days. Worth knowing when T5/T6 align dates with FedInvest.
- Smallest value: 0.69 bp on 2020-09-30; no zeros or negatives.

## Paper vs file

| Paper statistic | Paper | File | Verdict |
|---|---|---|---|
| Mean 1987–2011 | 3.61 | 3.61 | match |
| SD 1987–2011 | 2.17 | 2.17 | match (ddof=1; ddof=0 also 2.17) |
| 1987-10-19 (crash) | 13.31 | 13.31 | match |
| 2001-09-21 (first obs. after 9/11) | 12.54 | 12.54 | match; file has no rows 2001-09-11 to 2001-09-20 |
| Peak after Bear Stearns sale (Mar 2008) | 8.08 | 8.08 on 2008-03-26 | match |
| Above 15 bp after Lehman (Sep–Dec 2008) | > 15, sustained | first > 15 on 2008-10-28, last 2009-02-10; 71/71 days > 15 in that span; Sep–Dec 2008 max 20.47 on 2008-12-10 | consistent: the > 15 bp stretch is late Oct 2008 to Feb 2009, not Sep–Oct |

The file matches every figure in the paper to the reported precision, so the 1987–2011 part of
the series has not been materially revised since publication.

## Summary statistics (bp)

| Period | N | First | Last | Mean | SD | Min | Median | Max | Max date |
|---|---|---|---|---|---|---|---|---|---|
| 1987–2011 (paper sample) | 6249 | 1987-01-02 | 2011-12-30 | 3.61 | 2.17 | 1.01 | 3.18 | 20.47 | 2008-12-10 |
| 1987–1989 | 750 | 1987-01-02 | 1989-12-29 | 5.14 | 1.02 | 2.79 | 5.13 | 13.31 | 1987-10-19 |
| 1990s | 2502 | 1990-01-02 | 1999-12-31 | 3.30 | 1.04 | 1.66 | 3.12 | 8.03 | 1990-05-04 |
| 2000s | 2496 | 2000-01-03 | 2009-12-31 | 3.66 | 3.05 | 1.01 | 2.92 | 20.47 | 2008-12-10 |
| 2010s | 2501 | 2010-01-04 | 2019-12-31 | 1.82 | 0.67 | 0.72 | 1.74 | 4.58 | 2010-05-27 |
| 2020–2025 | 1502 | 2020-01-02 | 2025-12-31 | 2.12 | 0.92 | 0.69 | 1.89 | 6.43 | 2023-04-25 |
| 2012–2025 (post-paper) | 3502 | 2012-01-03 | 2025-12-31 | 1.83 | 0.74 | 0.69 | 1.70 | 6.43 | 2023-04-25 |
| Full 1987–2025 | 9751 | 1987-01-02 | 2025-12-31 | 2.97 | 1.99 | 0.69 | 2.47 | 20.47 | 2008-12-10 |

Notes: the 1980s row covers 1987–1989 only. In the figure each crisis marker is the series
maximum inside a short event window; for SVB that is 4.9 bp on 2023-03-13, but the 2020s high
of 6.43 bp comes later, on 2023-04-25.

## Ten largest values

| Rank | Date | Noise (bp) |
|---|---|---|
| 1 | 2008-12-10 | 20.47 |
| 2 | 2008-12-11 | 20.40 |
| 3 | 2008-12-09 | 20.02 |
| 4 | 2008-12-12 | 19.98 |
| 5 | 2008-12-15 | 19.92 |
| 6 | 2008-12-16 | 19.86 |
| 7 | 2008-11-06 | 19.85 |
| 8 | 2008-12-08 | 19.76 |
| 9 | 2008-12-05 | 19.31 |
| 10 | 2008-12-04 | 19.21 |

All ten fall in Nov–Dec 2008. The largest value outside the 2008–09 crisis is
13.31 bp on 1987-10-19.

## Known data issue: 2024-06-03

The sheet's note says the 4.31 bp value on 2024-06-03 is caused by two outlier bonds that the
4-SD filter failed to remove. The file shows 4.31 bp, against a median of 2.35 bp
over the surrounding two weeks, and it is the 2024 maximum. It is kept in the CSV as published.
Downstream users (T6 comparison, T8 signal) should treat it as a data error, e.g. by
excluding it from spike-matching or checking that a strategy does not trade on it.

## Figure

![Authors' noise series with crisis dates](../figures/noise_authors.png)
