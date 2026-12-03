# T4 · Bulk FedInvest price history (for the Claude desktop app)

Paste this whole file into a Claude desktop app chat that can drive a browser (Claude in
Chrome or the built-in browser) and has access to this repo folder.

## Goal

Save one FedInvest "Securities Price" CSV for **every business day** FedInvest offers, into
`final/data/raw/fedinvest/`. FedInvest rejects scripted HTTP requests, so this must be done
through a real browser session.

## Where

- FedInvest historical prices: start at
  <https://www.treasurydirect.gov/GA-FI/FedInvest/selectSecurityPriceDate>. If that URL has
  moved, find "Securities/Prices" on the FedInvest site.
- The page takes a date (month, day, year), shows the price table and offers a CSV download.

## Steps

1. **Probe the depth.** Find the earliest date the page accepts. Record it in
   `final/data/raw/fedinvest/README.md`.
2. **Test 5 dates first:** 2025-12-31, 2025-04-09, 2023-03-13, 2020-03-16 and the earliest date.
   Check that each saved file opens and has rows like
   `912797VW4,MARKET BASED BILL,0.0,11/10/2026,,0.000000,99.989333,100.000000`
   (CUSIP, type, rate, maturity date, call date, buy, sell, end-of-day).
3. **Download in this order:**
    1. 2025 back to the earliest date (this overlaps the authors' series and unblocks verification);
    2. 2026-01-02 to today.
   Skip weekends. On market holidays the page returns no data: log `status=holiday` and move on.
4. **Name each file by its price date:** `securityprice_YYYY-MM-DD.csv`. The CSV has no date
   column, so the file name is the only record of the date. Double-check the date shown on the page
   before saving.
5. **Keep `final/data/raw/fedinvest/manifest.csv` up to date as you go**, with columns
   `date,rows,status,note`. Status is `ok`, `holiday`, `empty` or `error`. Append a row after each date
   so a stopped session can resume from the last row.
6. **Be gentle with the site:** wait about 2–3 seconds between requests. If you see a block page or
   a CAPTCHA, stop and tell the person. Don't try to get around it.

## Done when

- The manifest has a row for every business day from the earliest date to today.
- Every `ok` row has a non-empty file with the right name.
- The README states the earliest date, the total number of files, and any gaps with reasons.

## Notes

- Commit in batches (for example one commit per year) on the `final` branch, with messages like
  `Add FedInvest prices for 2024`.
- Total size: assignment 5 files are about 30 KB each, so about 250 files a year is about 7–8 MB a year.
- Fetching coupon terms for matured CUSIPs is a separate follow-up (T5 prep). Leave it out of this task.
