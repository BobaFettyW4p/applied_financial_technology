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


def _run(rows):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "securityprice.csv"
        _write_csv(rows, path)
        return N.compute_noise(path, PRICE_DATE, reference_dir=None)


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


if __name__ == "__main__":
    unittest.main()
