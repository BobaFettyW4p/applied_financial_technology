# FedInvest security prices (raw, monthly sample)

"Securities Price" CSVs from TreasuryDirect FedInvest
(https://www.treasurydirect.gov/GA-FI/FedInvest/selectSecurityPriceDate), fetched through a real browser session.

- **Sampling: one price date per month, the last business day**, not every business day (scope cut for speed). If the last weekday has no data, the previous weekday is used (fallback noted in manifest.csv). Also included: the test dates 2025-04-09, 2023-03-13 and 2020-03-16. (2025-12-31 and 2008-05-30 are month-ends already.)
- File name: `securityprice_YYYY-MM-DD.csv` = price date. The CSV has no date column. Each file was checked: 8 columns, valid CUSIPs, and no maturity on or before the price date. Sample dates were cross-checked against the page's "Prices For" header during setup.
- Columns (no header row): CUSIP, security type, rate, maturity date, call date, buy, sell, end-of-day.
- **Earliest date with data: 2008-05-30.** The form accepts earlier dates but returns no prices (probed weekdays back to 2000).
- Months: 2008-05 to 2026-11 (223); months covered: 223; missing: none.
- Files (status ok): **226** (4 month-end fallbacks).
- Caveat: 4 early files (through 2008-08-29) have blank security-type and maturity-date columns; CUSIP and prices are present.

## Days tried without data
| date | status | reason |
|---|---|---|
| 2010-05-31 | error | 1 maturities on/before date |
| 2013-03-29 | empty | no data on page |
| 2018-03-30 | empty | no data on page |
| 2021-05-31 | holiday | Memorial Day |

`holiday` = US federal holiday (computed). `empty` = no prices on a non-federal-holiday weekday (e.g. a special closure).

## Extra daily files

Dec 4–31, 2025: daily files from an earlier daily download (`fedinvest_2025.zip`), kept for a daily overlap check with the authors series. Listed in manifest.csv with note "daily Dec 2025".
