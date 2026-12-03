"""Tests for final/data/processed/returns.csv (task T7).

Run from the repo root:  uv run --with pytest pytest final/tests/test_returns.py
"""

from pathlib import Path

import pandas as pd
import pytest

CSV = Path(__file__).resolve().parents[1] / "data" / "processed" / "returns.csv"


@pytest.fixture(scope="module")
def df() -> pd.DataFrame:
    return pd.read_csv(CSV, dtype={"date": str, "source": str})


def test_schema(df):
    assert list(df.columns) == ["date", "rm", "rf", "source"]
    assert pd.api.types.is_float_dtype(df["rm"])
    assert pd.api.types.is_float_dtype(df["rf"])
    assert set(df["source"]) <= {"french", "vti_dtb3"}
    assert df["date"].str.fullmatch(r"\d{4}-\d{2}-\d{2}").all()


def test_starts_1987_and_sources_ordered(df):
    assert df["date"].iloc[0] == "1987-01-02"
    # French block first, then the VTI/DTB3 splice; never interleaved.
    src = df["source"].tolist()
    if "vti_dtb3" in src:
        k = src.index("vti_dtb3")
        assert all(s == "french" for s in src[:k])
        assert all(s == "vti_dtb3" for s in src[k:])


def test_dates_sorted_unique(df):
    d = pd.to_datetime(df["date"])
    assert d.is_monotonic_increasing
    assert d.is_unique
    assert (d.dt.dayofweek < 5).all()


def test_no_nans(df):
    assert not df.isna().any().any()


def test_rm_bounds(df):
    assert (df["rm"].abs() < 0.25).all()
    crash = df.loc[df["date"] == "1987-10-19", "rm"]
    assert len(crash) == 1 and -0.19 < crash.iloc[0] < -0.15


def test_rf_bounds(df):
    assert (df["rf"] >= -0.0001).all()
    assert (df["rf"] < 0.001).all()  # < 0.1% a day (~29% a year)
