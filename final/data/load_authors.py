"""Convert the authors' daily noise series (Hu, Pan & Wang 2013) to a clean CSV.

Input : final/data/raw/Noise_Measure_2025.xlsx, sheet "Noise Measure", columns Date, Noise_bp
        (other columns hold a free-text note and are ignored).
Output: final/data/processed/noise_authors.csv with columns date,noise_bp
        (ISO dates, sorted ascending, no NaNs, no duplicate dates).

Quirk of the sheet: up to 2020-12-31 the Date column holds real Excel dates; from 2021-01-04
on it holds text in MM/DD/YYYY form. Both are parsed explicitly (no format guessing).

Run from the repo root:  uv run python final/data/load_authors.py
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "final/data/raw/Noise_Measure_2025.xlsx"
OUT = ROOT / "final/data/processed/noise_authors.csv"
SHEET = "Noise Measure"


def _parse_date(v) -> pd.Timestamp:
    if isinstance(v, (dt.datetime, dt.date)):
        return pd.Timestamp(v).normalize()
    if isinstance(v, str):
        return pd.to_datetime(v.strip(), format="%m/%d/%Y", errors="coerce")
    return pd.NaT


def read_sheet(path: Path = RAW) -> pd.DataFrame:
    """Return the raw Date/Noise_bp columns exactly as stored in the sheet (one row per data row)."""
    raw = pd.read_excel(path, sheet_name=SHEET, usecols=["Date", "Noise_bp"], dtype=object)
    return raw.dropna(how="all").reset_index(drop=True)


def load(path: Path = RAW) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (clean frame with date,noise_bp; frame of dropped rows with a reason)."""
    raw = read_sheet(path)
    df = pd.DataFrame(
        {
            "date": raw["Date"].map(_parse_date),
            "noise_bp": pd.to_numeric(raw["Noise_bp"], errors="coerce"),
        }
    )
    reason = pd.Series("", index=df.index)
    reason[df["date"].isna()] = "unparseable date"
    reason[(reason == "") & df["noise_bp"].isna()] = "missing/non-numeric noise"
    dup = df["date"].duplicated(keep="first") & (reason == "")
    reason[dup] = "duplicate date"
    dropped = raw.assign(reason=reason)[reason != ""]
    clean = df[reason == ""].sort_values("date").reset_index(drop=True)
    clean["date"] = clean["date"].dt.strftime("%Y-%m-%d")
    return clean, dropped


def main() -> None:
    clean, dropped = load()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    clean.to_csv(OUT, index=False, float_format="%.8f")
    print(f"Wrote {OUT.relative_to(ROOT)}: {len(clean)} rows, {clean['date'].iloc[0]} to {clean['date'].iloc[-1]}")
    if dropped.empty:
        print("Dropped rows: none")
    else:
        print(f"Dropped rows: {len(dropped)}")
        print(dropped.to_string())


if __name__ == "__main__":
    main()
