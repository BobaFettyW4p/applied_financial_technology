"""Tests for final/noise/noise.py (T2).

Run from the repo root:
    uv run python -m unittest final.tests.test_noise -v
"""

from __future__ import annotations

import calendar
import tempfile
import unittest
from datetime import date
from pathlib import Path

import numpy as np

from final.noise import noise as N

PRICE_DATE = date(2026, 11, 9)
SETTLE = date(2026, 11, 10)
TRUE = (0.042, -0.008, 0.012, -0.010, 1.2, 5.0)  # b0, b1, b2, b3, tau1, tau2


def _universe():
    """(cusip, kind, coupon, maturity) for bills (to 1y), notes (to 10y), bonds (to 30y)."""
    out, rng = [], np.random.default_rng(7)
    for k in range(1, 13):  # bills, roughly monthly
        y, m = divmod(SETTLE.month - 1 + k, 12)
        out.append((f"B{k:08d}", "MARKET BASED BILL", 0.0, date(SETTLE.year + y, m + 1, 3)))
    for k in range(1, 121):  # notes: one per month, alternating 15th and month-end
        y, m = divmod(SETTLE.month - 1 + k, 12)
        yy, mm = SETTLE.year + y, m + 1
        day = 15 if k % 2 else calendar.monthrange(yy, mm)[1]
        cpn = round(float(rng.uniform(0.005, 0.06)) * 8, 3) / 8
        out.append((f"N{k:08d}", "MARKET BASED NOTE", cpn, date(yy, mm, day)))
    for k, yrs in enumerate(range(3, 31)):  # bonds; those under 10y join the noise set
        cpn = round(float(rng.uniform(0.01, 0.07)) * 8, 3) / 8
        out.append((f"D{k:08d}", "MARKET BASED BOND", cpn, date(SETTLE.year + yrs, 2, 15)))
    # Non-universe rows must be dropped.
    out.append(("T00000001", "TIPS", 0.01, date(2030, 1, 15)))
    out.append(("F00000001", "MARKET BASED FRN", 0.04, date(2027, 1, 31)))
    return out


def _clean_prices(params, yield_shift_bp=None):
    """Clean prices off the NSS curve; yield_shift_bp maps cusip -> bp added to its yield."""
    rows = []
    for cusip, kind, cpn, mat in _universe():
        sec = N.build_security([cusip, kind, str(cpn), mat.strftime("%m/%d/%Y"), "",
                                "100", "100", "100"], SETTLE, {}, "mid")
        if sec is None:
            rows.append((cusip, kind, cpn, mat, 100.0))
            continue
        dirty = float(np.sum(sec.amounts * np.exp(-N.nss_zero(sec.times, *params) * sec.times)))
        shift = (yield_shift_bp or {}).get(cusip, 0.0)
        if shift:
            y = N.ytm(dirty, sec.periods, sec.amounts) + shift / 1e4
            dirty = N.price_from_yield(y, sec.periods, sec.amounts)
        rows.append((cusip, kind, cpn, mat, dirty - sec.accrued))
    return rows


def _write_csv(rows, path):
    with open(path, "w") as f:
        for cusip, kind, cpn, mat, clean in rows:
            p = f"{clean:.12f}"
            f.write(f"{cusip},{kind},{cpn},{mat.strftime('%m/%d/%Y')},,{p},{p},{p}\n")


def _run(rows, reference_dir=None, **kwargs):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "securityprice.csv"
        _write_csv(rows, path)
        return N.compute_noise(path, PRICE_DATE, reference_dir=reference_dir, **kwargs)


def _noise_cusips():
    return [c for c, kind, _, mat in _universe()
            if kind in ("MARKET BASED NOTE", "MARKET BASED BOND")
            and 1 <= (mat - SETTLE).days / N.YEAR <= 10]


class ExactCurve(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = _run(_clean_prices(TRUE))

    def test_noise_is_zero(self):
        self.assertLess(self.res["noise_bp"], 0.01)
        # n_filtered is not checked here: with errors at round-off level (~1e-6 bp) the
        # 4-sd rule is scale-free and can flag a bond or two, which changes nothing.

    def test_zero_curve_recovered(self):
        p = self.res["params"]
        fitted = (p["b0"], p["b1"], p["b2"], p["b3"], p["tau1"], p["tau2"])
        t = np.linspace(1, 10, 37)
        diff_bp = np.abs(N.nss_zero(t, *fitted) - N.nss_zero(t, *TRUE)) * 1e4
        self.assertLess(diff_bp.max(), 0.1)

    def test_sets(self):
        bonds = self.res["bonds"]
        self.assertEqual({b["type"] for b in bonds}, {"Bill", "Note", "Bond"})
        self.assertTrue(all(N.FIT_MIN <= b["years"] <= 10 for b in bonds if b["in_fit"]))
        noise = [b for b in bonds if b["in_noise"]]
        self.assertTrue(all(b["type"] != "Bill" and 1 <= b["years"] <= 10 for b in noise))
        self.assertTrue(all(b["in_fit"] for b in noise))
        self.assertEqual(self.res["n_noise"], len(_noise_cusips()))
        self.assertEqual(self.res["n_fit"], sum(b["in_fit"] for b in bonds))


class PerturbedYields(unittest.TestCase):
    SD = 3.0

    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(2013)
        cusips = _noise_cusips()
        cls.shocks = dict(zip(cusips, rng.normal(0, cls.SD, len(cusips))))
        cls.res = _run(_clean_prices(TRUE, cls.shocks))

    def test_rmse_recovered(self):
        planted = float(np.sqrt(np.mean(np.square(list(self.shocks.values())))))
        # The fit absorbs a little of the noise (6 parameters), so allow 15%.
        self.assertAlmostEqual(self.res["noise_bp"], planted, delta=0.15 * planted)
        self.assertEqual(self.res["n_filtered"], 0)

    def test_errors_track_shocks(self):
        err = {b["cusip"]: b["error_bp"] for b in self.res["bonds"] if b["in_noise"]}
        c = list(self.shocks)
        corr = np.corrcoef([self.shocks[k] for k in c], [err[k] for k in c])[0, 1]
        self.assertGreater(corr, 0.95)


class Outlier(unittest.TestCase):
    def test_planted_outlier_is_filtered(self):
        rng = np.random.default_rng(99)
        cusips = _noise_cusips()
        shocks = dict(zip(cusips, rng.normal(0, 3.0, len(cusips))))
        target = cusips[len(cusips) // 2]
        shocks[target] = 50.0
        res = _run(_clean_prices(TRUE, shocks))
        flagged = [b["cusip"] for b in res["bonds"] if b["filtered"]]
        self.assertEqual(flagged, [target])
        self.assertEqual(res["n_filtered"], 1)
        others = [v for k, v in shocks.items() if k != target]
        planted = float(np.sqrt(np.mean(np.square(others))))
        self.assertAlmostEqual(res["noise_bp"], planted, delta=0.2 * planted)


class Schema(unittest.TestCase):
    def test_output_contract(self):
        res = _run(_clean_prices(TRUE))
        for key, typ in [("date", str), ("noise_bp", float), ("n_fit", int),
                         ("n_noise", int), ("n_filtered", int), ("params", dict),
                         ("price_field", str), ("bonds", list)]:
            self.assertIn(key, res)
            self.assertIsInstance(res[key], typ, key)
        self.assertEqual(res["date"], "2026-11-09")
        self.assertEqual(res["price_field"], "mid")
        self.assertEqual(set(res["params"]), {"b0", "b1", "b2", "b3", "tau1", "tau2"})
        p = res["params"]
        self.assertGreater(p["b0"], 0)
        self.assertGreater(p["b0"] + p["b1"], 0)
        self.assertGreater(p["tau1"], 0)
        self.assertGreater(p["tau2"], 0)
        need = {"cusip": str, "type": str, "maturity": str, "years": float,
                "price_used": float, "market_ytm": float, "model_ytm": float,
                "error_bp": float, "in_fit": bool, "in_noise": bool, "filtered": bool}
        for b in res["bonds"]:
            for key, typ in need.items():
                self.assertIsInstance(b[key], typ, key)
            date.fromisoformat(b["maturity"])
        self.assertNotIn("T00000001", {b["cusip"] for b in res["bonds"]})
        self.assertNotIn("F00000001", {b["cusip"] for b in res["bonds"]})
        import json
        json.dumps(res)  # serializable


class Conventions(unittest.TestCase):
    def test_settlement_skips_weekend_and_holiday(self):
        self.assertEqual(N.next_business_day(date(2026, 11, 9)), date(2026, 11, 10))
        self.assertEqual(N.next_business_day(date(2026, 11, 10)), date(2026, 11, 12))  # Vet. Day
        self.assertEqual(N.next_business_day(date(2026, 11, 13)), date(2026, 11, 16))

    def test_par_bond_yield_equals_coupon(self):
        sec = N.build_security(["X", "MARKET BASED NOTE", "0.05", "11/10/2031", "",
                                "100", "100", "100"], SETTLE, {}, "mid")
        self.assertAlmostEqual(sec.accrued, 0.0)
        self.assertAlmostEqual(N.ytm(100.0, sec.periods, sec.amounts), 0.05, places=10)

    def test_mid_falls_back_to_end_of_day(self):
        self.assertEqual(N.pick_price(99.0, 99.5, 98.0, "mid"), (99.25, "mid"))
        self.assertEqual(N.pick_price(0.0, 99.5, 98.0, "mid"), (98.0, "end_of_day"))


# --- T3 method options ---------------------------------------------------------

def _shocks(seed, sd=3.0, outlier=None):
    rng = np.random.default_rng(seed)
    cusips = _noise_cusips()
    shocks = dict(zip(cusips, rng.normal(0, sd, len(cusips))))
    if outlier is not None:
        shocks[cusips[len(cusips) // 2]] = outlier
    return shocks


class Options(unittest.TestCase):
    """Each option on the synthetic universe: exact prices give zero noise, and the
    sets / filters do what they say."""

    @classmethod
    def setUpClass(cls):
        cls.exact = _clean_prices(TRUE)
        cls.shocks = _shocks(2013)
        cls.noisy = _clean_prices(TRUE, cls.shocks)
        cls.planted = float(np.sqrt(np.mean(np.square(list(cls.shocks.values())))))

    def test_defaults_unchanged(self):
        a = _run(self.noisy)
        b = _run(self.noisy, filter_sd=4.0, refit_after_filter=False, include_bills=True,
                 fit_max=10.0, weighting="duration", model="nss", noise_min=1.0,
                 noise_max=10.0, exclude_on_the_run=False)
        self.assertEqual(a["noise_bp"], b["noise_bp"])
        self.assertEqual(a["params"], b["params"])

    def test_weightings_and_fit_sets_exact(self):
        for kw in ({"weighting": "none"}, {"weighting": "yield"}, {"include_bills": False},
                   {"fit_max": 30.0}):
            with self.subTest(**kw):
                res = _run(self.exact, **kw)
                self.assertLess(res["noise_bp"], 0.01)

    def test_weightings_recover_planted_noise(self):
        for w in ("none", "yield"):
            with self.subTest(weighting=w):
                res = _run(self.noisy, weighting=w)
                self.assertAlmostEqual(res["noise_bp"], self.planted, delta=0.15 * self.planted)

    def test_fit_set_options(self):
        bonds = _run(self.exact, include_bills=False, fit_max=30.0)["bonds"]
        fit = [b for b in bonds if b["in_fit"]]
        self.assertFalse(any(b["type"] == "Bill" for b in fit))
        self.assertGreater(max(b["years"] for b in fit), 25)

    def test_nelson_siegel(self):
        ns_true = (0.042, -0.008, 0.012, 0.0, 1.2, 1.2)
        res = _run(_clean_prices(ns_true), model="ns")
        self.assertLess(res["noise_bp"], 0.01)
        self.assertEqual(res["params"]["b3"], 0.0)
        # On a true Svensson curve NS can't fit, so the noise is not zero.
        self.assertGreater(_run(self.exact, model="ns")["noise_bp"], 0.1)

    def test_noise_set_range(self):
        res = _run(self.exact, noise_min=2.0)
        noise = [b for b in res["bonds"] if b["in_noise"]]
        self.assertTrue(all(2.0 <= b["years"] <= 10 for b in noise))
        self.assertEqual(res["n_noise"], len(noise))
        self.assertLess(res["n_noise"], len(_noise_cusips()))

    def test_bad_options_raise(self):
        with self.assertRaises(ValueError):
            _run(self.exact, weighting="cubic")
        with self.assertRaises(ValueError):
            _run(self.exact, model="spline")


class FilterOptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shocks = _shocks(99, outlier=50.0)
        cls.target = _noise_cusips()[len(_noise_cusips()) // 2]
        cls.rows = _clean_prices(TRUE, cls.shocks)
        others = [v for k, v in cls.shocks.items() if k != cls.target]
        cls.planted = float(np.sqrt(np.mean(np.square(others))))
        cls.default = _run(cls.rows)

    def test_no_filter_keeps_outlier(self):
        res = _run(self.rows, filter_sd=None)
        self.assertEqual(res["n_filtered"], 0)
        self.assertGreater(res["noise_bp"], self.default["noise_bp"] + 1.0)

    def test_cutoffs(self):
        loose = _run(self.rows, filter_sd=20.0)
        self.assertEqual(loose["n_filtered"], 0)
        tight = _run(self.rows, filter_sd=1.0)  # sd is inflated by the outlier
        self.assertGreater(tight["n_filtered"], self.default["n_filtered"])
        self.assertLess(tight["noise_bp"], self.default["noise_bp"])

    def test_refit_after_filter(self):
        res = _run(self.rows, refit_after_filter=True)
        self.assertEqual(res["n_refits"], 1)
        b = {x["cusip"]: x for x in res["bonds"]}
        self.assertTrue(b[self.target]["filtered"])
        self.assertFalse(b[self.target]["in_fit"])
        self.assertEqual(res["n_filtered"], 1)
        # Without the outlier pulling the curve the others fit better.
        self.assertLessEqual(res["noise_bp"], self.default["noise_bp"])
        self.assertAlmostEqual(res["noise_bp"], self.planted, delta=0.15 * self.planted)

    def test_refit_iterate(self):
        res = _run(self.rows, refit_after_filter="iterate")
        self.assertGreaterEqual(res["n_refits"], 1)
        flagged = {x["cusip"] for x in res["bonds"] if x["filtered"]}
        self.assertIn(self.target, flagged)
        self.assertTrue(all(not x["in_fit"] for x in res["bonds"] if x["filtered"]))
        with self.assertRaises(ValueError):
            _run(self.rows, refit_after_filter="twice")

    def test_refit_is_noop_without_outliers(self):
        rows = _clean_prices(TRUE, _shocks(2013))
        a, b = _run(rows), _run(rows, refit_after_filter=True)
        self.assertEqual(a["n_filtered"], 0)
        self.assertEqual(b["n_refits"], 0)
        self.assertEqual(a["noise_bp"], b["noise_bp"])


class RequireMid(unittest.TestCase):
    def test_drops_coupon_issues_without_mid(self):
        rows = _clean_prices(TRUE)
        no_mid = {"N00000003", "N00000030"}  # a short note (fit only) and a noise-set note
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "securityprice.csv"
            with open(path, "w") as f:
                for cusip, kind, cpn, mat, clean in rows:
                    p = f"{clean:.12f}"
                    buy = "0" if cusip in no_mid or cusip == "B00000001" else p
                    f.write(f"{cusip},{kind},{cpn},{mat.strftime('%m/%d/%Y')},,"
                            f"{buy},{p},{p}\n")
            base = N.compute_noise(path, PRICE_DATE, reference_dir=None, require_mid=False)
            res = N.compute_noise(path, PRICE_DATE, reference_dir=None, require_mid=True)
        cusips = {b["cusip"] for b in res["bonds"]}
        self.assertFalse(no_mid & cusips)
        self.assertIn("B00000001", cusips)  # bills keep the end-of-day fallback
        self.assertEqual(res["n_dropped_no_mid"], 2)
        self.assertEqual(base["n_dropped_no_mid"], 0)
        self.assertEqual(res["n_noise"], base["n_noise"] - 1)
        self.assertEqual(res["n_fit"], base["n_fit"] - 2)
        self.assertTrue(res["options"]["require_mid"])


class OnTheRun(unittest.TestCase):
    def _reference(self, d):
        def auction(cusip, term, issue, reopening="No", kind="Note"):
            return {"cusip": cusip, "security_type": kind, "security_term": term,
                    "issue_date": issue, "reopening": reopening, "dated_date": issue,
                    "original_dated_date": "null", "first_int_payment_date": "null"}
        auctions = [
            auction("N00000024", "2-Year", "2026-10-31"),
            auction("N00000023", "2-Year", "2026-09-30"),
            auction("X00000025", "2-Year", "2026-11-30"),          # after settlement
            auction("N00000060", "5-Year", "2026-10-31"),
            auction("N00000059", "4-Year 11-Month", "2026-11-05", reopening="Yes"),
        ]
        (Path(d) / "auctions.json").write_text(__import__("json").dumps(auctions))

    def test_on_the_run_cusips(self):
        with tempfile.TemporaryDirectory() as d:
            self._reference(d)
            self.assertEqual(N.on_the_run_cusips(d, SETTLE), {"N00000024", "N00000060"})
        self.assertEqual(N.on_the_run_cusips(None, SETTLE), set())

    def test_exclude_on_the_run(self):
        rows = _clean_prices(TRUE)
        with tempfile.TemporaryDirectory() as d:
            self._reference(d)
            res = _run(rows, reference_dir=d, exclude_on_the_run=True)
        b = {x["cusip"]: x for x in res["bonds"]}
        self.assertFalse(b["N00000024"]["in_noise"])
        self.assertFalse(b["N00000060"]["in_noise"])
        self.assertTrue(b["N00000024"]["in_fit"])
        self.assertEqual(res["n_noise"], len(_noise_cusips()) - 2)
        self.assertEqual(res["excluded_cusips"], ["N00000024", "N00000060"])


if __name__ == "__main__":
    unittest.main()
