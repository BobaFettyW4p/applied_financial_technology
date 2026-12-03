# T2 · Noise engine and the 2026-11-09 value

## Result

| | 2026-11-09 (settle 2026-11-10) |
|---|---|
| **Noise** | **1.054 bp** |
| N fit (1m–10y bills, notes, bonds) | 286 (40 bills, 236 notes, 10 bonds) |
| N noise (1–10y notes and bonds) | 198 (190 notes, 8 bonds; all priced at the buy/sell mid) |
| N filtered (\|error\| > 4 sd) | 1: 912810FT0, 4.5% bond of Feb 2036, −16.1 bp (sd of errors 1.55 bp) |
| NSS params (decimal rates, years) | b0 = 0.053501, b1 = −0.013035, b2 = −0.006421, b3 = −0.017820, τ1 = 0.4489, τ2 = 2.7511 |

That is in line with the authors' series, which runs at about 1 bp in late 2025
(`Noise_Measure_2025.xlsx`: 0.89 to 1.31 bp over the last two weeks of December 2025).

![Nov 9 fit](../figures/noise_fit_2026-11-09.png)

Output: `final/data/processed/noise_day_2026-11-09.json` (the PLAN.md contract, plus a few
extra keys: `settlement`, `fit_rmse_bp_approx`, `error_sd_bp`, `n_starts`, `source_file`.
Each bond also has `coupon`, `price_source`, `accrued`, `dirty_price`, `model_dirty_price`
and `duration`).

## Usage

```bash
uv run python -m final.noise.noise --prices assignment_5/data/raw/securityprice.csv \
    --date 2026-11-09 --out final/data/processed/noise_day_2026-11-09.json
uv run python -m final.noise.plot_noise_fit --json final/data/processed/noise_day_2026-11-09.json \
    --out final/figures/noise_fit_2026-11-09.png
uv run python -m unittest final.tests.test_noise -v
```

```python
from final.noise.noise import compute_noise
res = compute_noise("path/securityprice_YYYY-MM-DD.csv", "YYYY-MM-DD",
                    reference_dir=[...] or None, price_field="mid")
```

The `--reference-dir` flag can be repeated. The default is assignment 5's `data/reference` and
`data/reference/history`. Pass `reference_dir=None` to build every schedule from the maturity
date alone. One day takes about 1.5 s.

## Method as implemented

1. **Universe.** FedInvest rows of type MARKET BASED BILL, NOTE or BOND with no call date. TIPS,
   FRNs and callables are dropped. The price is the mid of buy and sell when both are > 0,
   else end-of-day (recorded per bond in `price_source`). Rows are dropped if the price is ≤ 0,
   the market yield is negative, the bond has matured, or the reference dated date is after
   settlement (when-issued).
2. **Settlement.** The next business day after the price date, skipping weekends and Federal
   Reserve holidays (Fedwire; Saturday holidays are not moved to Friday).
3. **Cash flows and accrued interest.** Coupon dates run semiannually back from maturity under
   the month-end rule. Accrued interest is actual/actual within the coupon period. For a bond
   still in its first coupon period whose dated date is in the reference terms, the first coupon
   and the accrued interest are pro-rated over the quasi-coupon periods, so short or long first
   coupons are handled. These conventions are the same as assignment 5's `prepare_data.py`. On
   Nov 9 the accrued interest matches its `treasury_prices.csv` exactly for all 353 notes and
   bonds, and the generated coupon dates match the official TreasuryDirect schedules for all
   353 securities. Bills are one 100 cash flow, and their price is the dirty price.
4. **Yields.** Market and model yields come from one solver: the semiannual bond-equivalent
   yield that reprices the dirty price, `P = Σ CF_k (1 + y/2)^-(w + k)`, where w = days to the
   next coupon / days in the coupon period (street convention, compounded in the final period
   as well). For bills the exponent is days / 182.625. Because both yields use the same formula,
   the noise does not depend on that choice.
5. **Fit.** NSS forward curve, priced through its zero curve
   `z(m) = b0 + b1·φ(m/τ1) + b2·(φ(m/τ1) − e^(−m/τ1)) + b3·(φ(m/τ2) − e^(−m/τ2))`,
   where φ(x) = (1 − e^−x)/x. The discount factor is e^(−z·m), with m = days / 365.25. The
   objective is `Σ [(P_model − P_mkt)/D_mac]²` over the 1m–10y set, using dirty prices and the
   Macaulay duration in years at the market yield, held fixed. The constraints are enforced as
   bounds on the reparameterization (b0, b0 + b1, b2, b3, τ1, τ2): b0, b0 + b1 ∈ [1e−8, 1],
   b2, b3 ∈ [−1, 1], τ ∈ [1/52, 30]. The solver is SciPy `least_squares` (TRF) with an analytic
   Jacobian. There are 36 starting points, every τ1 < τ2 on the grid {0.25, 0.5, 1, 2, 3.5, 5,
   8, 12, 20}, with the β's started from an OLS of continuously compounded yields on the
   loadings. Each start runs for up to 150 evaluations, and the best one is then polished to
   convergence. The result is deterministic. Starts that drift to τ1 ≈ τ2 crawl, which is why
   they are capped.
6. **Noise.** The errors e_i = y_i − y_i(b) are taken over the 1–10y notes and bonds. The filter
   drops |e_i| > 4·sd(e), with sd the sample standard deviation (ddof = 1) of all noise-set
   errors. It is one pass, and the curve is **not** refit afterwards. The noise is
   √mean(e²) over the bonds that remain, in bp.

Maturities in years are (maturity − settlement) / 365.25. "1 month" is 1/12 year.

## Tests (`final/tests/test_noise.py`, 10 tests, all pass)

The synthetic universe has 12 bills, 120 notes (one a month, maturities alternating between the
15th and month-end, random coupons) and 28 bonds out to 30 years, plus a TIPS and an FRN that
must be dropped. Prices are taken off a known NSS curve and written to a FedInvest-format CSV,
so the parser is exercised too.

- (a) Exact prices: noise is 0.000000 bp, and the fitted zero curve matches the true one within
  2e−11 bp over 1–10y (tolerance 0.1 bp). The parameters are recovered to about 1e−9.
- (b) iid N(0, 3 bp) yield shocks on the 116 noise-set bonds: the noise is 2.73 bp against a
  planted RMS of 2.76 bp (tolerance 15%). The correlation between errors and shocks is > 0.95.
- (c) The same with one +50 bp shock: exactly that bond is filtered, and the noise is within 20%
  of the RMS of the other shocks.
- (d) Schema: keys and types of the contract, the constraints hold, and the output is JSON
  serializable.
- Conventions: settlement skips Veterans Day and weekends, a par bond's yield equals its coupon,
  and the mid falls back to end-of-day.

With exact prices the 4-sd rule can flag a bond or two, because errors at round-off (~1e−6 bp)
have no natural scale. The test does not assert n_filtered = 0 there.

## Smoke test on history files (not committed)

| Price date | Noise (bp) | N fit | N noise | N filtered |
|---|---|---|---|---|
| 2026-08-24 | 0.833 | 287 | 198 | 3 |
| 2026-09-21 | 0.956 | 287 | 198 | 2 |
| 2026-10-01 | 1.026 | 290 | 198 | 2 |
| 2026-10-20 | 1.141 | 286 | 198 | 1 |
| 2026-11-20 | 0.933 | 265 | 197 | 1 |

All are in the 0.8–1.2 bp range of the authors' late-2025 values. The 2026-11-20 file has
end-of-day = 0 and buy = 0 for some bills, so those bills fall out of the universe, and N fit is
lower.

## Sensitivities and open doubts

- **No refit after filtering** (as the spec says). The outlier is still in the fit and pulls the
  curve. With 912810FT0 (−16 bp) left in, the 8–10y notes all sit 1–2 bp above the fitted curve,
  which you can see in the figure. If that bond is removed from the input altogether, the Nov 9
  noise drops to **0.78 bp**, with 3 filtered. The paper describes no refit, so we keep one pass,
  but this is the biggest single lever, and it is worth checking against the authors' series in
  T5/T6. A cleaner variant would be fit → filter → refit → recompute.
- **Price field.** With end-of-day prices instead of the mid, the noise is 1.077 bp. The NSS
  parameters land at a different local optimum (b0 = 0.027, τ2 = 8.8), but the noise barely
  moves. NSS parameters are poorly identified, so downstream users should not read them as
  economic quantities.
- **Reference terms.** Running without reference terms (schedules from maturity only) gives
  1.0537 bp, the same to 4 decimals. Only bonds in an odd first coupon period depend on them.
  That matters for history where the terms are missing, but the effect is small.
- **Short coupon notes** (< 6 months) have no buy quote on FedInvest. They are priced at the
  end-of-day price, which is quoted in 1/32 and is worth 10–30 bp of yield at short durations.
  They are in the fit set (spec: from 1 month), so their errors (up to about 19 bp) inflate the
  fit RMSE (≈3 bp), but they get little weight in the 1–10y region. CRSP's bid/ask mids, which
  the paper uses, are finer. This could make the early fit noisier than the authors'.
- **Data source.** The paper uses CRSP daily quotes, and we use FedInvest prices (a different
  source with a different price-rounding grid). The level match with late 2025 suggests the
  difference is small, but T6's correlation check is the real test.
- **Bills** are fit-only. Their yields in the JSON use the compounded semiannual formula on
  days / 182.625, not the Treasury's money-market BEY for bills under 6 months.
