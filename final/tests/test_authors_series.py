"""Checks for final/data/processed/noise_authors.csv (T1).

Run from the repo root:  uv run python -m unittest final/tests/test_authors_series.py
"""

import sys
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "final/data"))

import load_authors  # noqa: E402

CSV = ROOT / "final/data/processed/noise_authors.csv"


class TestAuthorsSeries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = pd.read_csv(CSV, dtype=str)
        cls.df = pd.read_csv(CSV, parse_dates=["date"])

    def test_schema(self):
        self.assertEqual(list(self.raw.columns), ["date", "noise_bp"])
        self.assertTrue(self.raw["date"].str.fullmatch(r"\d{4}-\d{2}-\d{2}").all())
        self.assertTrue(pd.api.types.is_float_dtype(self.df["noise_bp"]))
        self.assertFalse(self.df.isna().any().any())

    def test_dates_sorted_and_unique(self):
        self.assertTrue(self.df["date"].is_monotonic_increasing)
        self.assertFalse(self.df["date"].duplicated().any())

    def test_row_count_matches_sheet(self):
        sheet = load_authors.read_sheet()
        self.assertEqual(len(self.df), len(sheet))

    def test_span(self):
        self.assertEqual(self.raw["date"].iloc[0], "1987-01-02")
        self.assertEqual(self.raw["date"].iloc[-1], "2025-12-31")

    def test_paper_anchor(self):
        v = self.df.set_index("date")["noise_bp"]
        self.assertAlmostEqual(v[pd.Timestamp("1987-10-19")], 13.31, places=2)


if __name__ == "__main__":
    unittest.main()
