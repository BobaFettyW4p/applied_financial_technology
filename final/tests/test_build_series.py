"""Tests for final/noise/build_series.py and price_files.py (T5) on a tiny synthetic fixture.

    uv run python -m unittest final.tests.test_build_series -v
"""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

import numpy as np

from final.noise import build_series as B
from final.noise import noise as N
from final.noise import price_files as PF

CURVE = (0.042, -0.008, 0.012, -0.010, 1.2, 5.0)


def _rows(price_date: date, seed=0):
    """FedInvest rows (8 strings) priced off CURVE plus small yield noise."""
    settle = N.next_business_day(price_date)
    rng = np.random.default_rng(seed)
    out = []
    specs = [(f"B{k:08d}", "MARKET BASED BILL", 0.0, date(2027, k, 3)) for k in range(1, 7)]
    specs += [(f"N{k:08d}", "MARKET BASED NOTE", 0.0125 + 0.0025 * (k % 9),
               date(2027 + k // 4, 2 + 3 * (k % 4), 15)) for k in range(1, 36)]
    for cusip, kind, cpn, mat in specs:
        sec = N.build_security([cusip, kind, str(cpn), mat.strftime("%m/%d/%Y"), "",
                                "100", "100", "100"], settle, {}, "mid")
        dirty = float(np.sum(sec.amounts * np.exp(-N.nss_zero(sec.times, *CURVE) * sec.times)))
        if kind != "MARKET BASED BILL":
            y = N.ytm(dirty, sec.periods, sec.amounts) + rng.normal(0, 1.5) / 1e4
            dirty = N.price_from_yield(y, sec.periods, sec.amounts)
        p = f"{dirty - sec.accrued:.6f}"
        out.append([cusip, kind, repr(cpn), mat.strftime("%m/%d/%Y"), "", p, p, p])
    out.append(["T00000001", "TIPS", "0.01", "01/15/2030", "", "99.5", "99.6", "99.55"])
    return out


def _write(path: Path, rows, header=None):
    with path.open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        if header:
            w.writerow(header)
        w.writerows(rows)


class Fixture(unittest.TestCase):
    """Folder A (preferred) and B (history), with a duplicate date, an unpublished file,
    a malformed file, a header/percent-rate file and a manifest row with no file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.a, self.b = root / "fedinvest", root / "history"
        self.a.mkdir(), self.b.mkdir()
        self.proc = root / "processed"
        d1, d2, d3, d4, d5 = (date(2026, 11, d) for d in (2, 3, 4, 5, 6))
        _write(self.a / "securityprice_2026-11-02.csv", _rows(d1, 1))
        _write(self.b / "securityprice_2026-11-02.csv", _rows(d1, 99))   # loses to A
        unpub = [r[:7] + ["0.000000"] for r in _rows(d2, 2)]
        _write(self.a / "securityprice_2026-11-03.csv", unpub)
        _write(self.b / "securityprice_2026-11-04.csv", [r[:5] for r in _rows(d3, 3)])
        rows5 = _rows(d4, 4)
        _write(self.b / "securityprice_2026-11-05.csv", rows5)
        # Same prices for a later day with a header, percent rates and odd type labels.
        self.alt = [[r[0], r[1].replace("MARKET BASED ", "Treasury ").title(),
                     repr(float(r[2]) * 100), *r[3:]] for r in rows5]
        (self.a / "manifest.csv").write_text(
            "date,rows,status,note\n2026-11-02,42,ok,\n2026-11-06,0,ok,\n2026-11-09,0,holiday,\n")
        self.paths = dict(cache_dir=self.proc / "noise_days",
                          out_csv=self.proc / "noise_fedinvest.csv",
                          failures_csv=self.proc / "noise_fedinvest_failures.csv")

    def tearDown(self):
        self.tmp.cleanup()

    def run_build(self, **kw):
        return B.build(folders=(self.a, self.b), use_reference=False, log=lambda *_: None,
                       **self.paths, **kw)

    def read(self, path):
        with path.open() as f:
            return list(csv.DictReader(f))

    def test_series_schema_dedupe_and_failures(self):
        s = self.run_build(workers=2)
        with self.paths["out_csv"].open() as f:
            header = next(csv.reader(f))
        self.assertEqual(header, B.SERIES_COLUMNS)
        self.assertEqual(header, ["date", "noise_bp", "n_fit", "n_noise", "n_filtered",
                                  "b0", "b1", "b2", "b3", "tau1", "tau2", "price_field"])
        rows = self.read(self.paths["out_csv"])
        self.assertEqual([r["date"] for r in rows], ["2026-11-02", "2026-11-05"])
        for r in rows:
            self.assertTrue(0 < float(r["noise_bp"]) < 5)
            self.assertEqual(r["price_field"], "mid")
            self.assertGreater(int(r["n_noise"]), 0)
        # Dedupe: 2026-11-02 comes from folder A.
        day = json.loads((self.paths["cache_dir"] / "noise_day_2026-11-02.json").read_text())
        self.assertIn("fedinvest", day["source_file"])
        for key in ("date", "noise_bp", "n_fit", "n_noise", "n_filtered", "params",
                    "price_field", "bonds"):
            self.assertIn(key, day)
        # Failures: unpublished, malformed, manifest says ok but no file. Holiday is not a failure.
        fails = {r["date"]: r for r in self.read(self.paths["failures_csv"])}
        self.assertEqual(list(fails.keys()), ["2026-11-03", "2026-11-04", "2026-11-06"])
        self.assertEqual(fails["2026-11-03"]["status"], "unpublished")
        self.assertEqual(fails["2026-11-04"]["status"], "bad_format")
        self.assertIn("5 columns", fails["2026-11-04"]["reason"])
        self.assertEqual(fails["2026-11-06"]["status"], "missing")
        with self.paths["failures_csv"].open() as f:
            self.assertEqual(next(csv.reader(f)), ["date", "file", "status", "reason"])
        self.assertFalse((self.paths["cache_dir"] / "noise_day_2026-11-03.json").exists())
        self.assertEqual(s["coverage"]["n_months"], 1)

    def test_caching(self):
        s1 = self.run_build(workers=1)
        self.assertEqual(s1["n_computed"], 2)
        cache = self.paths["cache_dir"] / "noise_day_2026-11-05.json"
        before = cache.read_text()
        s2 = self.run_build(workers=1)
        self.assertEqual((s2["n_cached"], s2["n_computed"]), (2, 0))
        self.assertEqual(cache.read_text(), before)
        self.assertEqual(len(self.read(self.paths["out_csv"])), 2)
        # A changed source file is recomputed; --force recomputes everything.
        src = self.b / "securityprice_2026-11-05.csv"
        _write(src, _rows(date(2026, 11, 5), 77))
        s3 = self.run_build(workers=1)
        self.assertEqual(s3["n_computed"], 1)
        self.assertNotEqual(cache.read_text(), before)
        s4 = self.run_build(workers=1, force=True)
        self.assertEqual(s4["n_computed"], 2)
        # Unpublished files can be let through on request, and are then not reused without it.
        s5 = self.run_build(workers=1, allow_unpublished=True)
        self.assertEqual(s5["n_computed"], 1)
        self.assertEqual(len(self.read(self.paths["out_csv"])), 3)
        s6 = self.run_build(workers=1)
        self.assertEqual(len(self.read(self.paths["out_csv"])), 2)
        self.assertEqual(s6["n_failed"], 3)

    def test_odd_format_is_normalized(self):
        _write(self.a / "securityprice_2026-11-05.csv", self.alt,
               header=["CUSIP", "SECURITY TYPE", "RATE", "MATURITY DATE", "CALL DATE",
                       "BUY", "SELL", "END OF DAY"])
        fc = PF.check_file(self.a / "securityprice_2026-11-05.csv")
        self.assertEqual(fc.status, "ok")
        self.assertFalse(fc.canonical)
        canon = PF.check_file(self.b / "securityprice_2026-11-05.csv")
        self.assertTrue(canon.canonical)
        self.assertEqual([r[:2] for r in fc.rows], [r[:2] for r in canon.rows])
        self.run_build(workers=1)
        day = json.loads((self.paths["cache_dir"] / "noise_day_2026-11-05.json").read_text())
        self.assertTrue(day["build"]["normalized"])
        ref = N.compute_noise(self.b / "securityprice_2026-11-05.csv", "2026-11-05", None)
        self.assertAlmostEqual(day["noise_bp"], ref["noise_bp"], places=6)


class TypeLabels(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(PF.normalize_type("MARKET BASED NOTE"), "MARKET BASED NOTE")
        self.assertEqual(PF.normalize_type("Treasury Bills"), "MARKET BASED BILL")
        self.assertEqual(PF.normalize_type("MARKET BASED FRN"), "MARKET BASED FRN")
        self.assertEqual(PF.normalize_type("Treasury Inflation-Protected Note"), "TIPS")
        self.assertIsNone(PF.normalize_type("ZERO COUPON"))


if __name__ == "__main__":
    unittest.main()
