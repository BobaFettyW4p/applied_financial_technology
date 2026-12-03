"""Hu, Pan & Wang (2013) "noise" measure for one day of FedInvest Treasury prices.

Method (final/PLAN.md, "Method spec"):

1. Universe: non-callable bills, notes and bonds (no TIPS, no FRNs), price > 0,
   market yield >= 0. Price used = mid of buy/sell when both are > 0, else end-of-day.
2. Fit set: remaining maturity 1 month to 10 years (bills included).
3. Fit a Svensson (NSS) instantaneous forward curve
       f(m) = b0 + b1 e^(-m/t1) + b2 (m/t1) e^(-m/t1) + b3 (m/t2) e^(-m/t2)
   with b0 > 0, b0 + b1 > 0, t1 > 0, t2 > 0, by minimizing
       sum_i [(P_i(b) - P_i) / D_i]^2
   over dirty prices, D_i = Macaulay duration (years) at the market yield.
   A grid of (t1, t2) starting values is tried and the best fit kept.
4. Noise set: notes and bonds with 1 to 10 years to maturity. For each, the market
   yield y_i and the model yield y_i(b) (the YTM of the model dirty price) are both
   semiannual bond-equivalent yields on the dirty price, from the same solver.
5. Errors e_i = y_i - y_i(b) in bp; drop |e_i| > 4 * sd(e) (one pass, no refit);
   noise = sqrt(mean(e_i^2)) over the rest.

Coupon schedule and accrued-interest conventions follow
assignment_5/scripts/prepare_data.py (actual/actual within the coupon period, coupon
dates semiannual back from maturity with the month-end rule, dated date for bonds in
their first coupon period); the 8-column headerless FedInvest layout follows its
load_prices(). The fitting and yield code is new: assignment 5 fitted other objectives
(zero-curve NSS / splines on dollar-duration-scaled errors), not the paper's.

Usage (from the repo root):

    uv run python -m final.noise.noise --prices assignment_5/data/raw/securityprice.csv \
        --date 2026-11-09 --out final/data/processed/noise_day_2026-11-09.json
"""

from __future__ import annotations

import argparse
import calendar
import csv
import json
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from scipy.optimize import brentq, least_squares

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REFERENCE = [ROOT / "assignment_5" / "data" / "reference",
                     ROOT / "assignment_5" / "data" / "reference" / "history"]

TYPES = {"MARKET BASED BILL": "Bill", "MARKET BASED NOTE": "Note", "MARKET BASED BOND": "Bond"}
YEAR = 365.25
FIT_MIN, FIT_MAX = 1 / 12, 10.0
NOISE_MIN, NOISE_MAX = 1.0, 10.0
FILTER_SD = 4.0
# Starting values for (tau1, tau2), in years. Every pair with tau1 < tau2 is tried.
TAU_GRID = (0.25, 0.5, 1.0, 2.0, 3.5, 5.0, 8.0, 12.0, 20.0)
TAU_BOUNDS = (1 / 52, 30.0)
EPS = 1e-8
GRID_MAX_NFEV = 150  # per start; the best start is then polished


# --- Calendar -------------------------------------------------------------------

def _us_federal_holidays(year: int) -> set[date]:
    """Federal Reserve (Fedwire) holidays, observed dates. Settlement can't fall on these."""
    def nth_weekday(month, weekday, n):
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)

    def last_weekday(month, weekday):
        d = date(year, month, calendar.monthrange(year, month)[1])
        return d - timedelta(days=(d.weekday() - weekday) % 7)

    def observed(d):  # Sat -> Fri is not observed by the Fed; Sun -> Mon is.
        return d + timedelta(days=1) if d.weekday() == 6 else d

    days = {
        observed(date(year, 1, 1)), nth_weekday(1, 0, 3), nth_weekday(2, 0, 3),
        last_weekday(5, 0), observed(date(year, 7, 4)), nth_weekday(9, 0, 1),
        nth_weekday(10, 0, 2), observed(date(year, 11, 11)), nth_weekday(11, 3, 4),
        observed(date(year, 12, 25)),
    }
    if year >= 2021:
        days.add(observed(date(year, 6, 19)))
    if year < 1986:  # MLK day observed from 1986
        days.discard(nth_weekday(1, 0, 3))
    return days


def next_business_day(d: date) -> date:
    d += timedelta(days=1)
    while d.weekday() >= 5 or d in _us_federal_holidays(d.year):
        d += timedelta(days=1)
    return d


# --- Coupon schedule ---------------------------------------------------------

def _is_month_end(d: date) -> bool:
    return d.day == calendar.monthrange(d.year, d.month)[1]


def _add_months(d: date, months: int, month_end: bool) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    last = calendar.monthrange(y, m)[1]
    return date(y, m, last if month_end else min(d.day, last))


def quasi_coupon_dates(maturity: date, before: date) -> list[date]:
    """Semiannual dates back from maturity (month-end rule) until one is <= `before`."""
    eom = _is_month_end(maturity)
    dates, k = [maturity], 1
    while dates[-1] > before:
        dates.append(_add_months(maturity, -6 * k, eom))
        k += 1
    return dates[::-1]


# --- Reference terms (dated date / first coupon date) ------------------------

def _d(value) -> date | None:
    if not value or value == "null":
        return None
    return date.fromisoformat(str(value)[:10])


def load_terms(reference_dir) -> dict[str, dict]:
    """cusip -> {'dated': date, 'first_coupon': date | None} from auctions.json and
    additional_terms.json in one or more reference dirs (assignment 5 layout).
    The original auction (not a reopening) carries the interest schedule."""
    if reference_dir is None:
        return {}
    dirs = [reference_dir] if isinstance(reference_dir, (str, Path)) else list(reference_dir)
    rows: dict[str, list] = {}
    for d in map(Path, dirs):
        p = d / "auctions.json"
        if p.exists():
            for r in json.loads(p.read_text()):
                rows.setdefault(r["cusip"], []).append((
                    r.get("reopening") != "No", _d(r.get("issue_date")),
                    _d(r.get("original_dated_date")) or _d(r.get("dated_date")),
                    _d(r.get("first_int_payment_date"))))
        p = d / "additional_terms.json"
        if p.exists():
            for cusip, items in json.loads(p.read_text()).items():
                for r in items:
                    rows.setdefault(cusip, []).append((
                        r.get("reopening") != "No", _d(r.get("issueDate")),
                        _d(r.get("originalDatedDate")) or _d(r.get("datedDate")),
                        _d(r.get("firstInterestPaymentDate"))))
    terms = {}
    for cusip, items in rows.items():
        items = [i for i in items if i[2] is not None]
        if items:
            _, _, dated, first = min(items, key=lambda i: (i[0], i[1] or date.max))
            terms[cusip] = {"dated": dated, "first_coupon": first}
    return terms


# --- Securities --------------------------------------------------------------

@dataclass
class Security:
    cusip: str
    type: str
    coupon: float           # annual, decimal
    maturity: date
    clean: float
    price_source: str       # "mid" | "end_of_day" | "buy" | "sell"
    accrued: float = 0.0
    periods: np.ndarray = field(default=None)   # cash-flow times in half-years (YTM)
    times: np.ndarray = field(default=None)     # cash-flow times in years, ACT/365.25 (curve)
    amounts: np.ndarray = field(default=None)
    years: float = 0.0
    schedule: str = "generated"

    @property
    def dirty(self) -> float:
        return self.clean + self.accrued


def read_fedinvest(path) -> list[list[str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [r for r in csv.reader(f) if r]
    if rows and rows[0][1].strip().upper() not in TYPES and not rows[0][0][:1].isdigit():
        rows = rows[1:]  # header row
    return rows


def pick_price(buy: float, sell: float, eod: float, price_field: str):
    if price_field == "mid":
        if buy > 0 and sell > 0:
            return (buy + sell) / 2, "mid"
        return eod, "end_of_day"
    value = {"buy": buy, "sell": sell, "end_of_day": eod, "eod": eod}[price_field]
    return value, "end_of_day" if price_field == "eod" else price_field


def build_security(row, settle: date, terms: dict, price_field: str) -> Security | None:
    cusip, kind, rate, maturity, call_date, buy, sell, eod = (x.strip() for x in row[:8])
    kind = TYPES.get(kind.upper())
    if kind is None or call_date:
        return None
    m, d, y = map(int, maturity.split("/"))
    mat = date(y, m, d)
    if mat <= settle:
        return None
    clean, source = pick_price(float(buy or 0), float(sell or 0), float(eod or 0), price_field)
    if not clean > 0:
        return None
    sec = Security(cusip, kind, float(rate), mat, clean, source)
    sec.years = (mat - settle).days / YEAR
    if kind == "Bill":
        sec.periods = np.array([(mat - settle).days / (YEAR / 2)])
        sec.times = np.array([sec.years])
        sec.amounts = np.array([100.0])
        return sec

    half = 100 * sec.coupon / 2
    q = quasi_coupon_dates(mat, settle)          # q[0] <= settle < q[1]
    prev, nxt = q[0], q[1]
    w = (nxt - settle).days / (nxt - prev).days
    pays = q[1:]
    amounts = [half] * len(pays)
    accrued = half * (settle - prev).days / (nxt - prev).days
    t = terms.get(cusip)
    if t and t["dated"] is not None:
        dated = t["dated"]
        if dated > settle:
            return None  # not yet accruing (when-issued)
        first = t["first_coupon"]
        if first is None:
            first = next(x for x in quasi_coupon_dates(mat, dated)[1:])
        sec.schedule = "reference"
        if settle < first:
            # First coupon period (possibly short or long): coupon and accrual are
            # c/2 times the fraction of each quasi period covered (actual/actual).
            grid = quasi_coupon_dates(mat, dated)
            grid = [x for x in grid if x <= first] if first in grid else grid

            def frac(start, end):
                total = 0.0
                for a, b in zip(grid, grid[1:]):
                    lo, hi = max(a, start), min(b, end)
                    if hi > lo:
                        total += (hi - lo).days / (b - a).days
                return total

            if first in pays:
                k = pays.index(first)
                pays = pays[k:]
                amounts = [half * frac(dated, first)] + [half] * (len(pays) - 1)
                accrued = half * frac(dated, settle)
                offset = k  # first payment is k quasi periods after nxt
            else:
                offset = 0
        else:
            offset = 0
    else:
        offset = 0
    amounts[-1] += 100.0
    sec.accrued = accrued
    sec.periods = w + offset + np.arange(len(pays), dtype=float)
    sec.times = np.array([(p - settle).days / YEAR for p in pays])
    sec.amounts = np.array(amounts)
    return sec


# --- Yields ------------------------------------------------------------------

def price_from_yield(y: float, periods, amounts) -> float:
    return float(np.sum(amounts * (1 + y / 2) ** (-periods)))


def ytm(price: float, periods, amounts) -> float:
    """Semiannual bond-equivalent yield (decimal) that reprices the dirty price."""
    return brentq(lambda y: price_from_yield(y, periods, amounts) - price,
                  -0.5, 2.0, xtol=1e-14, rtol=1e-14, maxiter=200)


def macaulay_duration(y: float, periods, amounts) -> float:
    pv = amounts * (1 + y / 2) ** (-periods)
    return float(np.sum(pv * periods / 2) / np.sum(pv))


# --- NSS curve ---------------------------------------------------------------

def _phi(x):
    """(1 - e^-x) / x with the x -> 0 limit."""
    x = np.asarray(x, dtype=float)
    small = np.abs(x) < 1e-8
    safe = np.where(small, 1.0, x)
    return np.where(small, 1.0 - x / 2, -np.expm1(-safe) / safe)


def _dphi(x):
    """Derivative of (1 - e^-x) / x."""
    x = np.asarray(x, dtype=float)
    small = np.abs(x) < 1e-4
    safe = np.where(small, 1.0, x)
    return np.where(small, -0.5 + x / 3, (np.exp(-safe) * (1 + safe) - 1) / safe ** 2)


def nss_zero(t, b0, b1, b2, b3, tau1, tau2):
    """Continuously compounded zero rate implied by the NSS forward curve."""
    t = np.asarray(t, dtype=float)
    x1, x2 = t / tau1, t / tau2
    p1, p2 = _phi(x1), _phi(x2)
    return b0 + b1 * p1 + b2 * (p1 - np.exp(-x1)) + b3 * (p2 - np.exp(-x2))


def nss_forward(t, b0, b1, b2, b3, tau1, tau2):
    t = np.asarray(t, dtype=float)
    x1, x2 = t / tau1, t / tau2
    return b0 + b1 * np.exp(-x1) + b2 * x1 * np.exp(-x1) + b3 * x2 * np.exp(-x2)


def par_yield(T, params):
    """Semiannual coupon (decimal) that prices a T-year bond at a clean price of 100
    off the zero curve (coupons every half year back from T; accrued interest on the
    current half year subtracted, so the curve is smooth between whole periods)."""
    n = int(np.ceil(T * 2 - 1e-9))
    t = T - 0.5 * np.arange(n)[::-1]
    disc = np.exp(-nss_zero(t, *params) * t)
    accrued_frac = 1 - t[0] / 0.5
    return 2 * (1 - disc[-1]) / (np.sum(disc) - accrued_frac)


class _Flows:
    """All fit-set cash flows flattened for vectorized pricing."""

    def __init__(self, secs):
        self.t = np.concatenate([s.times for s in secs])
        self.a = np.concatenate([s.amounts for s in secs])
        self.idx = np.concatenate([np.full(len(s.times), i) for i, s in enumerate(secs)])
        self.n = len(secs)

    def prices(self, params):
        z = nss_zero(self.t, *params)
        return np.bincount(self.idx, weights=self.a * np.exp(-z * self.t), minlength=self.n)

    def jacobian(self, x):
        """d price / d x for x = (b0, b0 + b1, b2, b3, tau1, tau2), analytic."""
        b0, b1, b2, b3, tau1, tau2 = _to_params(x)
        t = self.t
        x1, x2 = t / tau1, t / tau2
        e1, e2 = np.exp(-x1), np.exp(-x2)
        p1, p2 = _phi(x1), _phi(x2)
        # dz/dtau via d phi(t/tau)/dtau = phi'(x) * (-x/tau) and d e^-x/dtau = e^-x * x/tau.
        dp1 = _dphi(x1) * (-x1 / tau1)
        dp2 = _dphi(x2) * (-x2 / tau2)
        dz = np.column_stack([
            1 - p1,                                   # b0 (b1 = s - b0)
            p1,                                       # s = b0 + b1
            p1 - e1,                                  # b2
            p2 - e2,                                  # b3
            (b1 + b2) * dp1 - b2 * e1 * x1 / tau1,    # tau1
            b3 * (dp2 - e2 * x2 / tau2),              # tau2
        ])
        pv = self.a * np.exp(-nss_zero(t, b0, b1, b2, b3, tau1, tau2) * t)
        w = -(pv * t)[:, None] * dz
        return np.column_stack([np.bincount(self.idx, weights=w[:, k], minlength=self.n)
                                for k in range(6)])


def _to_params(x):
    b0, s, b2, b3, tau1, tau2 = x
    return (b0, s - b0, b2, b3, tau1, tau2)


def fit_nss(secs, dirty, duration, tau_grid=TAU_GRID):
    """Minimize sum(((P_model - P) / D)^2). Returns (params, sse, n_starts)."""
    flows = _Flows(secs)
    dirty, duration = np.asarray(dirty), np.asarray(duration)

    def resid(x):
        return (flows.prices(_to_params(x)) - dirty) / duration

    def jac(x):
        return flows.jacobian(x) / duration[:, None]

    # Starting betas: OLS of continuously compounded yields on NSS zero loadings.
    yld = np.array([_cc_yield(s, p) for s, p in zip(secs, dirty)])
    tm = np.array([s.years for s in secs])
    # Parameterization x = (b0, b0 + b1, b2, b3, tau1, tau2) turns the constraints into bounds.
    lo = [EPS, EPS, -1.0, -1.0, TAU_BOUNDS[0], TAU_BOUNDS[0]]
    hi = [1.0, 1.0, 1.0, 1.0, TAU_BOUNDS[1], TAU_BOUNDS[1]]
    def solve(x0, max_nfev):
        return least_squares(resid, x0, jac=jac, bounds=(lo, hi), method="trf",
                             x_scale="jac", ftol=1e-14, xtol=1e-14, gtol=1e-14,
                             max_nfev=max_nfev)

    best = (math.inf, None)
    starts = [(t1, t2) for t1 in tau_grid for t2 in tau_grid if t1 < t2]
    for tau1, tau2 in starts:
        x1, x2 = tm / tau1, tm / tau2
        p1, p2 = _phi(x1), _phi(x2)
        X = np.column_stack([np.ones_like(tm), p1, p1 - np.exp(-x1), p2 - np.exp(-x2)])
        beta = np.linalg.lstsq(X, yld, rcond=None)[0]
        x0 = np.array([beta[0], beta[0] + beta[1], beta[2], beta[3], tau1, tau2])
        x0 = np.clip(x0, np.array(lo) + 1e-6, np.array(hi) - 1e-6)
        sol = solve(x0, GRID_MAX_NFEV)
        sse = float(np.sum(sol.fun ** 2))
        if sse < best[0] - 1e-18:
            best = (sse, sol.x)
    # Polish the best start to full convergence (starts drifting to tau1 ~ tau2,
    # where b2 and b3 are collinear, crawl; capping them on the grid saves ~10x time).
    sol = solve(best[1], 5000)
    sse, x = float(np.sum(sol.fun ** 2)), sol.x
    return tuple(float(v) for v in _to_params(x)), sse, len(starts)


def _cc_yield(sec, dirty):
    y = ytm(dirty, sec.periods, sec.amounts)
    return 2 * math.log1p(y / 2)


# --- Noise -------------------------------------------------------------------

def compute_noise_from_securities(secs, price_date: date, settle: date,
                                  price_field: str = "mid") -> dict:
    """Core engine on already-built securities (used by compute_noise and the tests)."""
    rows = []
    for s in secs:
        y = ytm(s.dirty, s.periods, s.amounts)
        if y < 0:
            continue  # spec: exclude negative yields
        rows.append((s, y, macaulay_duration(y, s.periods, s.amounts)))
    fit = [r for r in rows if FIT_MIN <= r[0].years <= FIT_MAX]
    params, sse, n_starts = fit_nss([r[0] for r in fit], [r[0].dirty for r in fit],
                                    [r[2] for r in fit])

    bonds = []
    for s, y, dur in rows:
        disc = np.exp(-nss_zero(s.times, *params) * s.times)
        model_dirty = float(np.sum(s.amounts * disc))
        y_model = ytm(model_dirty, s.periods, s.amounts)
        bonds.append({
            "cusip": s.cusip, "type": s.type, "coupon": round(s.coupon * 100, 6),
            "maturity": s.maturity.isoformat(), "years": round(s.years, 6),
            "price_used": round(s.clean, 6), "price_source": s.price_source,
            "accrued": round(s.accrued, 8), "dirty_price": round(s.dirty, 8),
            "model_dirty_price": round(model_dirty, 8), "duration": round(dur, 6),
            "market_ytm": round(y * 100, 8), "model_ytm": round(y_model * 100, 8),
            "error_bp": round((y - y_model) * 1e4, 6),
            "in_fit": FIT_MIN <= s.years <= FIT_MAX,
            "in_noise": s.type != "Bill" and NOISE_MIN <= s.years <= NOISE_MAX,
            "filtered": False,
            "_err": (y - y_model) * 1e4,
        })

    noise_set = [b for b in bonds if b["in_noise"]]
    errs = np.array([b["_err"] for b in noise_set])
    sd = float(np.std(errs, ddof=1)) if len(errs) > 1 else 0.0
    keep = []
    for b, e in zip(noise_set, errs):
        if sd > 0 and abs(e) > FILTER_SD * sd:
            b["filtered"] = True
        else:
            keep.append(e)
    noise_bp = float(np.sqrt(np.mean(np.square(keep)))) if keep else float("nan")
    for b in bonds:
        del b["_err"]
    bonds.sort(key=lambda b: (b["maturity"], b["cusip"]))

    b0, b1, b2, b3, tau1, tau2 = params
    return {
        "date": price_date.isoformat(),
        "settlement": settle.isoformat(),
        "noise_bp": round(noise_bp, 6),
        "n_fit": len(fit),
        "n_noise": len(noise_set),
        "n_filtered": sum(b["filtered"] for b in noise_set),
        "params": {"b0": b0, "b1": b1, "b2": b2, "b3": b3, "tau1": tau1, "tau2": tau2},
        "price_field": price_field,
        # (P_model - P) / D_mac ~ P/(1+y/2) * dy, so this is roughly the fit RMSE in bp.
        "fit_rmse_bp_approx": round(math.sqrt(sse / len(fit)) * 1e4 / 100, 6),
        "error_sd_bp": round(sd, 6),
        "n_starts": n_starts,
        "bonds": bonds,
    }


def compute_noise(prices_csv, price_date, reference_dir=DEFAULT_REFERENCE,
                  price_field: str = "mid", settlement=None) -> dict:
    """Noise (bp) for one FedInvest price file. See the module docstring and final/PLAN.md.

    prices_csv: FedInvest securityprice CSV (8 columns, headerless).
    price_date: date or ISO string; settlement defaults to the next business day.
    reference_dir: dir or list of dirs with auctions.json / additional_terms.json
        (assignment 5 layout), used for dated dates of bonds in their first coupon
        period; None to generate every schedule from the maturity date alone.
    price_field: "mid" (buy/sell mid, else end-of-day), "buy", "sell" or "end_of_day".
    """
    if isinstance(price_date, str):
        price_date = date.fromisoformat(price_date)
    settle = settlement or next_business_day(price_date)
    if isinstance(settle, str):
        settle = date.fromisoformat(settle)
    terms = load_terms(reference_dir)
    secs = [s for r in read_fedinvest(prices_csv)
            if (s := build_security(r, settle, terms, price_field)) is not None]
    out = compute_noise_from_securities(secs, price_date, settle, price_field)
    out["source_file"] = str(prices_csv)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Hu-Pan-Wang noise for one FedInvest file.")
    ap.add_argument("--prices", required=True, type=Path)
    ap.add_argument("--date", required=True, help="price date, YYYY-MM-DD")
    ap.add_argument("--reference-dir", type=Path, action="append",
                    help="reference terms dir (repeatable); default: assignment 5's")
    ap.add_argument("--price-field", default="mid",
                    choices=["mid", "buy", "sell", "end_of_day"])
    ap.add_argument("--settlement", default=None, help="override, YYYY-MM-DD")
    ap.add_argument("--out", type=Path, help="write the result JSON here")
    args = ap.parse_args(argv)
    res = compute_noise(args.prices, args.date, args.reference_dir or DEFAULT_REFERENCE,
                        args.price_field, args.settlement)
    p = res["params"]
    print(f"{res['date']}: noise {res['noise_bp']:.3f} bp | N fit {res['n_fit']}, "
          f"N noise {res['n_noise']}, filtered {res['n_filtered']} | "
          f"b0 {p['b0']:.5f} b1 {p['b1']:.5f} b2 {p['b2']:.5f} b3 {p['b3']:.5f} "
          f"tau1 {p['tau1']:.3f} tau2 {p['tau2']:.3f}")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, indent=2) + "\n")
        print(f"wrote {args.out}")
    return res


if __name__ == "__main__":
    main()
