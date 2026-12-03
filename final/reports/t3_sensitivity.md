# T3 · Sensitivity of the noise value to method choices

Each row changes one choice from the spec default (PLAN.md, as built in T2), except the last
two, which combine changes. Noise is in bp. "Δ normal" is the mean change against the
default over the six normal days (all but Oct 13/14), with its range. "Δ Oct 13/14" is the
mean change on the two days where the default fit breaks down (see below).

Days: 2026-11-09 (`assignment_5/data/raw/securityprice.csv`) and the history files for
08-24, 09-21, 10-01, 10-20 and 11-19. Oct 13 and 14 were added at the coordinator's request
after T5 flagged them. Reference terms come from `assignment_5/data/reference{,/history}`.

| Group | Variant | 08-24 | 09-21 | 10-01 | 10-13 | 10-14 | 10-20 | 11-09 | 11-19 | Δ normal (range) | Δ Oct 13/14 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| — | **Default** (mid, 4 sd one pass, bills in, fit 1m–10y, 1/D, NSS, noise 1–10y) | **0.833** | **0.956** | **1.026** | **2.824** | **2.671** | **1.141** | **1.054** | **0.904** | — | — |
| 1 price | End-of-day | 1.177 | 1.143 | 1.403 | 3.042 | 2.767 | 1.063 | 1.077 | 0.948 | +0.15 (−0.08, +0.38) | +0.16 |
| 1 price | Sell | 1.151 | 0.983 | 1.457 | 2.889 | 2.661 | 0.998 | 1.002 | 0.940 | +0.10 (−0.14, +0.43) | +0.03 |
| 1 price | Buy | 0.872 | 1.253 | 0.994 | 1.300 | 1.248 | 1.299 | 1.254 | 1.061 | +0.14 (−0.03, +0.30) | −1.47 |
| 1 price | **require_mid** (drop notes/bonds with no buy/sell mid) | 0.842 | 1.081 | 0.882 | 1.212 | 1.097 | 1.129 | 1.058 | 0.873 | −0.01 (−0.14, +0.13) | **−1.59** |
| 2 filter | Refit once after removing outliers | 0.834 | 0.922 | 0.977 | 2.824 | 2.671 | 1.108 | 0.995 | 0.824 | −0.04 (−0.08, 0.00) | 0.00 |
| 2 filter | Refit and re-filter until stable | 0.725 | 0.692 | 0.860 | 2.824 | 2.671 | 0.838 | 0.774 | 0.669 | −0.23 (−0.30, −0.11) | 0.00 |
| 2 filter | No filter | 1.292 | 1.262 | 1.340 | 2.824 | 2.671 | 1.525 | 1.552 | 1.607 | +0.44 (+0.31, +0.70) | 0.00 |
| 2 filter | 3 sd | 0.758 | 0.831 | 0.906 | 2.358 | 2.240 | 0.947 | 0.911 | 0.904 | −0.11 (−0.19, 0.00) | −0.45 |
| 2 filter | 6 sd | 0.956 | 1.049 | 1.026 | 2.824 | 2.671 | 1.141 | 1.054 | 0.904 | +0.04 (0.00, +0.12) | 0.00 |
| 3 fit set | No bills | 0.813 | 1.049 | 3.233 | 2.740 | 2.595 | 1.057 | 0.984 | 0.900 | +0.35 (−0.08, +2.21) | −0.08 |
| 3 fit set | Fit 1m–30y | 1.188 | 1.227 | 1.337 | 4.122 | 3.894 | 1.519 | 1.393 | 2.034 | +0.46 (+0.27, +1.13) | +1.26 |
| 4 weighting | Unweighted price errors | 0.816 | 1.020 | 0.860 | 1.112 | 1.065 | 1.072 | 1.029 | 0.863 | −0.04 (−0.17, +0.07) | −1.66 |
| 4 weighting | Fit in yield space | 0.835 | 0.957 | 0.935 | 2.828 | 2.669 | 1.142 | 1.054 | 0.898 | −0.02 (−0.09, 0.00) | 0.00 |
| 5 model | Nelson–Siegel | 3.925 | 1.984 | 3.517 | 3.327 | 3.289 | 2.456 | 2.876 | 2.942 | +1.97 (+1.03, +3.09) | +0.56 |
| 6 noise set | 2–10y | 0.677 | 0.697 | 0.954 | 2.899 | 2.799 | 0.959 | 0.922 | 0.806 | −0.15 (−0.26, −0.07) | +0.10 |
| 6 noise set | Excluding on-the-run | 0.838 | 0.956 | 1.025 | 2.750 | 2.598 | 1.143 | 1.050 | 0.909 | 0.00 (0.00, +0.01) | −0.07 |
| 7 combined | require_mid + refit once | 0.826 | 1.052 | 0.868 | 1.196 | 1.072 | 1.096 | 1.001 | 0.789 | −0.05 (−0.16, +0.10) | −1.61 |
| 7 combined | require_mid + refit and re-filter | 0.717 | 0.938 | 0.788 | 1.089 | 0.973 | 0.820 | 0.782 | 0.628 | −0.21 (−0.32, −0.02) | −1.72 |

Data (one row per variant × day, with N fit, N noise, N filtered, the error sd and the NSS
parameters): `final/data/processed/t3_sensitivity.csv`. To regenerate (about 2 min on 10
cores):

```bash
uv run python -m final.noise.sensitivity
```

For scale, the authors' series runs at 0.89–1.31 bp over the last two weeks of 2025. The
default already sits in that band on every normal day (0.83–1.14 bp). On the six normal
days, the choices that matter by more than 0.2 bp are the model (NS: +2 bp), the filter
(off: +0.44; iterated refit: −0.23), and extending the fit set to 30 years (+0.46). Price
field, weighting, the 2–10y noise set, the 3 or 6 sd cut-offs and on-the-run exclusion each
move it by 0.15 bp or less on average.

## What each choice does

1. **Price field.** Mid, sell and end-of-day differ by 0.1–0.4 bp on a given day, with no
   consistent sign. End-of-day is higher on 5 of 6 normal days and sell on 4 of 6, in line
   with the 1/32 tick adding rounding noise. Buy is higher on 5 of 6 days, but it fixes Oct 13/14,
   because FedInvest quotes no buy price for short coupon issues, so they drop out (see
   require_mid). The mid is the right choice: it is what CRSP gives the paper.
2. **Filter.** The filter is the biggest lever after the model. With no filter the noise
   rises by 0.3–0.7 bp, since one or two bad quotes dominate. A 6 sd cut-off is nearly the
   same as 4 sd, and 3 sd cuts 0.1–0.2 bp. **The refit question:**
   - Refitting once after dropping the 4 sd outliers moves the noise by only −0.04 bp on
     average (Nov 9: 1.054 → 0.995). Removing one bad bond barely moves an NSS curve fitted
     to about 286 bonds.
   - T2's 0.78 bp came from re-applying the filter after the refit. Once the outlier is
     gone the sd shrinks (1.55 → about 1.0 bp on Nov 9), so 4 more old off-the-run bonds
     (912810FB9, FG8, FP8 and 912828YS3) cross 4 sd. Iterating to a fixed point gives
     0.774 bp on Nov 9 with 5 filtered, and about −0.23 bp across days (4–7 filtered). So
     the real lever is **iterating the filter**, not the refit.
3. **Fit set.** Bills anchor the short end. Without them, Oct 1 jumps to 3.23 bp: the fit
   chases the coarse end-of-day short coupon notes and lands on τ1 = 0.03, the same failure
   as Oct 13/14. Adding 10–30y bonds forces the 1–10y region to compromise with the long end
   and raises the noise by 0.3–1.1 bp.
4. **Weighting.** Fitting in yield space gives the same answer as 1/D within 0.1 bp. That is
   expected, since a price error divided by duration is the first-order yield error.
   Unweighted price errors are within about 0.17 bp on normal days. They avoid the Oct 13/14
   failure only because they barely weight the short notes that cause it.
5. **Model.** Nelson–Siegel cannot fit the 2026 curve shape (a short-end hump plus a dip at
   2–3y): +1–3 bp, with errors that are mostly curve misfit rather than noise. Svensson, as
   the paper uses, is necessary.
6. **Noise set.** A 2–10y set drops the 1–2y notes, whose errors are slightly larger
   (−0.15 bp). Excluding the on-the-run 2, 3, 5, 7 and 10y notes changes nothing (|Δ| ≤ 0.07
   bp): they are 5 of about 198 bonds, so any on-the-run premium in their FedInvest prices is
   too small to show in the RMSE. On-the-run issues come from the latest original (non-reopening)
   auction per term with issue date ≤ settlement, in `auctions.json` / `additional_terms.json`.

## Oct 13 and 14: `require_mid`, bounds and the τ grid

On these days the default gives 2.82 and 2.67 bp, with τ1 = 0.0198 / 0.0192 (the lower bound
is 1/52 = 0.0192), b2 = −1 (at its bound), a fit RMSE of about 11 bp and no bonds filtered.
The cause is the 26–27 coupon notes and bonds with less than 6 months to maturity. FedInvest
gives them no buy quote, so the default prices them at end-of-day in 1/32nds. Those with
1–3 months left sit in the fit set (≥ 1 month), and there a 1/32 tick is worth 30–150 bp of
yield (Oct 13: 912810EY0 at 0.09 y has +151 bp). Under 1/D weighting each counts as much as
a 10y note, so the fit bends a very short hump (τ1 → 0) to chase them, and that distorts
1–10y. None of these issues is in the noise set (all are under 1 year), so they hurt only
through the curve.

Fragility checks (scratch runs, values in bp):

| Change | Oct 13 | Oct 14 | Nov 9 | Fit RMSE Oct 13 |
|---|---|---|---|---|
| Default | 2.824 | 2.671 | 1.054 | 11.0 |
| Denser τ grid (18 values, 0.05–25 y) | 2.824 | 2.668 | 1.054 | 11.0 |
| \|b2\|, \|b3\| ≤ 5 instead of 1 | 2.824 | 2.668 | 1.054 | 11.0 |
| τ ≥ 1 month | 2.308 | 2.122 | 1.054 | 12.2 |
| τ ≥ 3 months | 1.171 | 1.151 | 1.054 | 12.8 |
| require_mid | 1.212 | 1.097 | 1.058 | 2.2 |
| require_mid + τ ≥ 3 months | 1.212 | 1.097 | 1.058 | 2.2 |

- **The optimizer is not at fault.** A denser grid finds the same optimum, so the
  pathological curve really is the best fit to these data under the 1/D objective. Widening
  the b2 bound changes nothing (b2 settles at −1.007), so that bound is incidental.
- **The τ1 lower bound is the one that bites.** Raising it to 3 months restores a sane noise,
  but the fit RMSE gets worse (12.8 bp), because the bad quotes are still in the fit. This
  treats the symptom.
- **require_mid fixes the cause.** Fit RMSE is 2.2 bp, τ1 = 0.38, and the noise is 1.21 / 1.10
  bp, in line with the neighbouring days. Once the bad quotes are gone the τ bound no longer
  binds. On normal days require_mid changes the noise by −0.01 bp on average (range −0.14 to
  +0.13), and on Nov 9 by +0.004 bp.

## Recommendation

- **Keep the spec default** for: Svensson, the 1/D weighting (yield-space fitting is the same
  in practice), bills in a 1m–10y fit set, a 1–10y noise set with on-the-run issues kept, and
  the 4 sd cut-off. No deviation on these is closer to the paper, and the level already
  matches the authors' late-2025 range.
- **Make `require_mid=True` the default for the production series (T5).** The paper uses CRSP
  bid/ask mids for every issue, so an end-of-day price in 1/32nds standing in for a missing
  mid is a FedInvest artifact, not part of the method. Requiring a real mid is closer to the
  paper. It removes the Oct 13/14 failures (2.8 → 1.2 bp), leaves normal days unchanged on
  average, and drops only coupon issues with under 6 months left (never in the noise set).
  Bills keep the end-of-day fallback. The engine default is still `False`, as requested; to
  flip it, change the keyword default and PLAN.md's "Price convention" row ("mid; notes and
  bonds without a mid are dropped").
- **For T6, settle the refit question empirically.** Run the series three ways, all with
  require_mid: one pass (spec), refit once (−0.05 bp on average), and refit plus re-filter
  until stable (−0.21 bp; Nov 9 0.78 bp). Compare each with the authors' series on level and
  correlation. The paper describes a single filter pass, so keep it unless the iterated
  version is clearly closer. A level gap of about 0.2 bp is within what this choice alone
  explains, and correlation should be the deciding metric.
- Don't read the NSS parameters as economics: they swing between local optima while the
  noise moves by under 0.1 bp (see T2).

## Engine changes (`final/noise/noise.py`)

All are keyword-only arguments of `compute_noise` (and `compute_noise_from_securities`).
The defaults reproduce T2 bit for bit (Nov 9: 1.053722 bp, same parameters).

| Keyword | Default | Values |
|---|---|---|
| `price_field` | `"mid"` | `"end_of_day"`, `"sell"`, `"buy"` (existing) |
| `require_mid` | `False` | `True`: drop notes and bonds without buy > 0 and sell > 0 |
| `filter_sd` | `4.0` | any cut-off; `None` or `0` turns the filter off |
| `refit_after_filter` | `False` | `True` (drop outliers, refit once, no re-filter); `"iterate"` (re-filter and refit until stable, at most `MAX_REFITS = 10`) |
| `include_bills` | `True` | `False` |
| `fit_min`, `fit_max` | 1/12, 10 | years |
| `weighting` | `"duration"` | `"none"`, `"yield"` (exact yield errors; vectorized Newton YTM, analytic Jacobian via dy/dP) |
| `model` | `"nss"` | `"ns"` (b3 = 0, τ2 reported = τ1; 9 τ starts) |
| `noise_min`, `noise_max` | 1, 10 | years |
| `exclude_on_the_run` | `False` | `True`; uses the new `on_the_run_cusips(reference_dir, settle)` |

New output keys (in addition to the contract): `options`, `n_refits`, `n_dropped_no_mid`,
and `excluded_cusips` when on-the-run issues are excluded. With a refit, `in_fit` is false for
the dropped bonds, and `error_bp` / `params` are those of the final fit. `fit_nss` gained
`weighting`, `model` and `market_yield`, and the b2/b3 bound is now the constant `B23_BOUND`.
New script: `final/noise/sensitivity.py`. Tests: `final/tests/test_noise.py`, now 25 tests
(T2's 10 unchanged plus 15 for the new options), all passing in about 35 s.
