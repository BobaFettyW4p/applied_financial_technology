"""Build final/data/processed/returns.csv: daily market (rm) and risk-free (rf) returns (task T7).

Sources
- Ken French Data Library, "Fama/French 3 Factors [Daily]": rm = (Mkt-RF + RF)/100, rf = RF/100,
  source = "french".
- After French's last date: rm = VTI total return from yfinance adjusted closes, rf = FRED DTB3
  (percent, annualized) converted to daily as (1 + y/100)**(1/252) - 1, forward-filled over FRED
  gaps; source = "vti_dtb3".

Raw downloads are cached under final/data/raw/returns/ so reruns work offline. Pass --refresh to
re-download. The validation report goes to final/reports/t7_returns.md.

Run from the repo root:  uv run python final/data/fetch_returns.py [--refresh]
"""

from __future__ import annotations

import argparse
import io
import zipfile
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

REPO = Path(__file__).resolve().parents[2]
RAW_DIR = REPO / "final" / "data" / "raw" / "returns"
OUT_CSV = REPO / "final" / "data" / "processed" / "returns.csv"
REPORT = REPO / "final" / "reports" / "t7_returns.md"

START = pd.Timestamp("1987-01-02")
FRENCH_URL = (
    "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
    "F-F_Research_Data_Factors_daily_CSV.zip"
)
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3"
# Generic User-Agent, no personal info. (FRED rejects browser-like agents, so keep it plain.)
HEADERS = {"User-Agent": "finance-coursework-fetch/1.0"}

FRENCH_ZIP = RAW_DIR / "F-F_Research_Data_Factors_daily_CSV.zip"
FRED_CSV = RAW_DIR / "DTB3.csv"
VTI_CSV = RAW_DIR / "VTI.csv"

# Known full-day NYSE closures other than weekends/standard holidays, used to annotate gaps.
KNOWN_CLOSURES = {
    "1994-04-27": "Nixon funeral",
    "2001-09-11": "9/11 (closed 9/11-9/14)",
    "2004-06-11": "Reagan funeral",
    "2007-01-02": "Ford national day of mourning",
    "2012-10-29": "Hurricane Sandy (closed 10/29-10/30)",
    "2018-12-05": "G.H.W. Bush funeral",
    "2025-01-09": "Carter national day of mourning",
}


# ----------------------------------------------------------------------------------------------
# Download / cache
# ----------------------------------------------------------------------------------------------

def _get(url: str) -> bytes:
    r = requests.get(url, headers=HEADERS, timeout=120)
    r.raise_for_status()
    return r.content


def fetch_raw(refresh: bool) -> dict[str, str]:
    """Download raw files into RAW_DIR if missing (or if refresh). Returns a status note per source."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    notes = {}

    for name, path, fn in [
        ("french", FRENCH_ZIP, lambda: _get(FRENCH_URL)),
        ("fred", FRED_CSV, lambda: _get(FRED_URL)),
        ("vti", VTI_CSV, _download_vti),
    ]:
        if path.exists() and not refresh:
            notes[name] = f"cached {path.name}, downloaded {datetime.fromtimestamp(path.stat().st_mtime):%Y-%m-%d %H:%M}"
            continue
        try:
            data = fn()
            path.write_bytes(data)
            notes[name] = f"downloaded {datetime.now():%Y-%m-%d %H:%M}"
        except Exception as e:  # keep going on the cache if a source is down
            if path.exists():
                notes[name] = f"download FAILED ({e!r}); using older cache"
            else:
                raise RuntimeError(f"{name}: source unreachable and no cache: {e!r}") from e
    return notes


def _download_vti() -> bytes:
    import yfinance as yf

    df = yf.download("VTI", start="2001-01-01", auto_adjust=False, progress=False, actions=False)
    if df.empty:
        raise RuntimeError("yfinance returned no VTI data")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df[["Open", "High", "Low", "Close", "Adj Close", "Volume"]]
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df.index.name = "date"
    # Drop today's bar if the market has not closed yet (it would be an intraday price).
    now_ny = datetime.now(ZoneInfo("America/New_York"))
    if now_ny.time() < time(16, 30):
        df = df[df.index < pd.Timestamp(now_ny.date())]
    buf = io.StringIO()
    df.to_csv(buf, date_format="%Y-%m-%d")
    return buf.getvalue().encode()


# ----------------------------------------------------------------------------------------------
# Parse
# ----------------------------------------------------------------------------------------------

def load_french() -> pd.DataFrame:
    with zipfile.ZipFile(FRENCH_ZIP) as z:
        text = z.read(z.namelist()[0]).decode("latin-1")
    rows = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 5 and parts[0].isdigit() and len(parts[0]) == 8:
            rows.append(parts)
    df = pd.DataFrame(rows, columns=["date", "mkt_rf", "smb", "hml", "rf"])
    df["date"] = pd.to_datetime(df["date"], format="%Y%m%d")
    for c in ["mkt_rf", "smb", "hml", "rf"]:
        df[c] = df[c].astype(float) / 100.0
    df["rm"] = df["mkt_rf"] + df["rf"]
    return df.set_index("date").sort_index()


def load_dtb3() -> pd.Series:
    df = pd.read_csv(FRED_CSV)
    df.columns = ["date", "DTB3"]
    df["date"] = pd.to_datetime(df["date"])
    df["DTB3"] = pd.to_numeric(df["DTB3"], errors="coerce")  # "." -> NaN
    return df.set_index("date")["DTB3"].sort_index()


def load_vti() -> pd.DataFrame:
    df = pd.read_csv(VTI_CSV, parse_dates=["date"]).set_index("date").sort_index()
    df = df[~df.index.duplicated(keep="last")]
    df["ret"] = df["Adj Close"].pct_change()
    return df


def dtb3_daily(dtb3: pd.Series, dates: pd.DatetimeIndex) -> pd.Series:
    """Daily rf on `dates` from DTB3, forward-filled over FRED gaps (holidays, missing values)."""
    s = dtb3.ffill().reindex(dtb3.index.union(dates)).ffill().reindex(dates)
    return (1.0 + s / 100.0) ** (1.0 / 252.0) - 1.0


# ----------------------------------------------------------------------------------------------
# Build
# ----------------------------------------------------------------------------------------------

def build(french: pd.DataFrame, vti: pd.DataFrame, dtb3: pd.Series) -> pd.DataFrame:
    fr = french.loc[french.index >= START, ["rm", "rf"]].copy()
    fr["source"] = "french"
    last_french = fr.index.max()

    v = vti.loc[vti.index > last_french, "ret"].dropna()
    splice = pd.DataFrame({"rm": v, "rf": dtb3_daily(dtb3, v.index)})
    splice["source"] = "vti_dtb3"

    out = pd.concat([fr, splice]).sort_index()
    out.index.name = "date"
    return out


# ----------------------------------------------------------------------------------------------
# Validation report
# ----------------------------------------------------------------------------------------------

def _pct(x: float, d: int = 2) -> str:
    return f"{100 * x:.{d}f}%"


def validate(out, french, vti, dtb3, notes) -> str:
    lines = []
    add = lines.append
    last_french = out.index[out["source"] == "french"].max()
    n_splice = int((out["source"] == "vti_dtb3").sum())

    add("# T7 · Market and risk-free daily returns: validation\n")
    add(f"Generated {datetime.now():%Y-%m-%d %H:%M} by `final/data/fetch_returns.py`.\n")
    add("Output: `final/data/processed/returns.csv` (`date,rm,rf,source`, simple daily returns in decimals).\n")

    add("## Sources\n")
    add("| Source | Use | Status |")
    add("|---|---|---|")
    add(f"| Ken French, Fama/French 3 Factors [Daily] | rm = Mkt-RF + RF, rf = RF (÷100) | {notes['french']} |")
    add(f"| yfinance VTI adjusted close | rm after French's last date | {notes['vti']} |")
    add(f"| FRED DTB3 | rf after French's last date, (1+y/100)^(1/252)−1, ffilled | {notes['fred']} |")
    add("")

    add("## Coverage\n")
    add(f"- Date range: {out.index.min():%Y-%m-%d} to {out.index.max():%Y-%m-%d}, {len(out):,} rows.")
    add(f"- Last French date: **{last_french:%Y-%m-%d}**.")
    add(f"- Days from the VTI/DTB3 splice: **{n_splice}** "
        f"({out.index[out.source == 'vti_dtb3'].min():%Y-%m-%d} to {out.index.max():%Y-%m-%d}).")
    add(f"- Raw DTB3 last observation: {dtb3.dropna().index.max():%Y-%m-%d}; "
        f"VTI last close: {vti.index.max():%Y-%m-%d}.")
    add("")

    # --- Missing trading days ---
    add("## Missing trading days\n")
    expected = french.index[french.index >= START].union(vti.index[vti.index >= START])
    missing = expected.difference(out.index)
    extra = out.index.difference(expected)
    add("Expected calendar = union of French dates (from 1987-01-02) and VTI dates (the NYSE calendar "
        "after 2001-06).")
    add(f"- Expected trading days missing from the output: **{len(missing)}**"
        + (": " + ", ".join(f"{d:%Y-%m-%d}" for d in missing) if len(missing) else "."))
    add(f"- Output days not in the expected calendar: {len(extra)}.")
    ov = (french.index >= vti.index.min()) & (french.index <= vti.index.max())
    f_ov = french.index[ov]
    v_ov = vti.index[(vti.index >= f_ov.min()) & (vti.index <= f_ov.max())]
    add(f"- On the overlap, dates in French but not VTI: {len(f_ov.difference(v_ov))}"
        + _list(f_ov.difference(v_ov)) + f"; in VTI but not French: {len(v_ov.difference(f_ov))}"
        + _list(v_ov.difference(f_ov)) + ".")
    # Weekdays absent from the output: should all be exchange holidays.
    gaps = []
    d = out.index
    for a, b in zip(d[:-1], d[1:]):
        wk = pd.bdate_range(a + pd.Timedelta(days=1), b - pd.Timedelta(days=1))
        if len(wk) >= 2:
            note = "; ".join(v for k, v in KNOWN_CLOSURES.items() if a < pd.Timestamp(k) < b)
            gaps.append((a, b, len(wk), note))
    add(f"- Stretches with 2+ consecutive missing weekdays (single-day holidays are not listed): {len(gaps)}.")
    if gaps:
        add("")
        add("| Last day before | Next day | Weekdays missing | Note |")
        add("|---|---|---|---|")
        for a, b, n, note in gaps:
            add(f"| {a:%Y-%m-%d} | {b:%Y-%m-%d} | {n} | {note or 'holiday + adjacent holiday/weekend'} |")
    add("")

    # --- Overlap French vs VTI ---
    add("## French vs VTI on the overlap\n")
    j = pd.DataFrame({"french": french["rm"], "vti": vti["ret"]}).dropna()
    corr = j["french"].corr(j["vti"])
    diff = j["vti"] - j["french"]
    td = diff.mean() * 252
    te = diff.std() * np.sqrt(252)
    g_f = (1 + j["french"]).prod()
    g_v = (1 + j["vti"]).prod()
    yrs = len(j) / 252
    cagr_gap = g_v ** (1 / yrs) - g_f ** (1 / yrs)
    add(f"Overlap {j.index.min():%Y-%m-%d} to {j.index.max():%Y-%m-%d}, {len(j):,} days.\n")
    add("| Metric | Value |")
    add("|---|---|")
    add(f"| Correlation of daily rm (French vs VTI) | **{corr:.4f}** |")
    add(f"| Annualized tracking difference, mean(VTI − French)×252 | **{_pct(td, 3)}** |")
    add(f"| CAGR difference (VTI − French) | {_pct(cagr_gap, 3)} |")
    add(f"| Annualized tracking error, sd(VTI − French)×√252 | {_pct(te, 3)} |")
    add(f"| Largest absolute daily difference | {_pct(diff.abs().max(), 3)} on {diff.abs().idxmax():%Y-%m-%d} |")
    jr = pd.DataFrame({"french": french["rf"], "dtb3": dtb3_daily(dtb3, french.index)}).dropna()
    jr = jr[jr.index >= j.index.min()]
    add(f"| French RF vs DTB3-implied daily rf, annualized mean gap (DTB3 − French) | "
        f"{_pct((jr['dtb3'] - jr['french']).mean() * 252, 3)} |")
    add(f"| Correlation of French RF and DTB3-implied daily rf | {jr['french'].corr(jr['dtb3']):.4f} |")
    add("")
    add(f"Pass: correlation > 0.99 → **{'yes' if corr > 0.99 else 'NO'}**.")
    add("VTI carries a small expense ratio (0.03% now, higher early on) and tracks CRSP US Total Market "
        "rather than the CRSP value-weighted NYSE/AMEX/NASDAQ universe, so a small negative tracking "
        "difference is expected. Day-level differences also come from close-price timing (ETF close "
        "vs index constituents' closes).\n")

    # --- Decade stats ---
    add("## Annualized mean and volatility by decade\n")
    add("Mean = daily mean × 252, vol = daily sd × √252 (arithmetic).\n")
    add("| Decade | Days | rm mean | rm vol | rf mean | rf vol |")
    add("|---|---|---|---|---|---|")
    dec = (out.index.year // 10) * 10
    for k, g in out.groupby(dec):
        lab = f"{k}s ({g.index.min():%Y}–{g.index.max():%Y})"
        add(f"| {lab} | {len(g):,} | {_pct(g.rm.mean() * 252)} | {_pct(g.rm.std() * np.sqrt(252))} | "
            f"{_pct(g.rf.mean() * 252)} | {_pct(g.rf.std() * np.sqrt(252), 3)} |")
    add(f"| Full period | {len(out):,} | {_pct(out.rm.mean() * 252)} | {_pct(out.rm.std() * np.sqrt(252))} | "
        f"{_pct(out.rf.mean() * 252)} | {_pct(out.rf.std() * np.sqrt(252), 3)} |")
    add("")

    # --- Growth of $1 ---
    yrs_all = len(out) / 252
    gm = (1 + out.rm).prod()
    gr = (1 + out.rf).prod()
    add("## Growth of $1\n")
    add(f"From {out.index.min():%Y-%m-%d} to {out.index.max():%Y-%m-%d}:\n")
    add(f"- Market (rm): **${gm:,.2f}** (CAGR {_pct(gm ** (1 / yrs_all) - 1)})")
    add(f"- Risk-free (rf): **${gr:,.2f}** (CAGR {_pct(gr ** (1 / yrs_all) - 1)})")
    add("")

    # --- Sanity ---
    add("## Sanity checks\n")
    big = out[out.rm.abs() >= 0.10]
    add(f"- Days with |rm| ≥ 10%: " + ", ".join(f"{d:%Y-%m-%d} ({_pct(r)})" for d, r in big.rm.items()) + ".")
    add(f"- 1987-10-19 rm: {_pct(out.loc['1987-10-19', 'rm'])}.")
    add(f"- Max |rm|: {_pct(out.rm.abs().max())}; min rf: {out.rf.min():.6f}; NaNs: {int(out[['rm','rf']].isna().sum().sum())}.")
    add("")

    add("## Notes and caveats\n")
    add("- French RF is the 1-month T-bill and is rounded to 0.01% per day (so many days show 0.0001 "
        "or 0.0000 in low-rate periods); the splice uses the 3-month bill (DTB3), as specified. "
        "The two series are compared above.")
    add("- DTB3 is a discount-basis yield; it is used as-is in (1 + y/100)^(1/252) − 1 per the spec. "
        "rf on day t uses the DTB3 value dated t (forward-filled when FRED has no value).")
    add("- VTI returns use yfinance `Adj Close` (dividends and splits). Yahoo can revise adjusted "
        "closes; the cached `VTI.csv` fixes the values used here.")
    add("- French is updated monthly with a lag, so a `--refresh` run later will move the splice point.")
    return "\n".join(lines) + "\n"


def _list(idx) -> str:
    if len(idx) == 0:
        return ""
    return " (" + ", ".join(f"{d:%Y-%m-%d}" for d in idx[:20]) + (" ..." if len(idx) > 20 else "") + ")"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="re-download all raw files")
    args = ap.parse_args()

    notes = fetch_raw(args.refresh)
    french, vti, dtb3 = load_french(), load_vti(), load_dtb3()
    out = build(french, vti, dtb3)

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    out.reset_index().to_csv(OUT_CSV, index=False, date_format="%Y-%m-%d", float_format="%.8f")

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(validate(out, french, vti, dtb3, notes))

    print(f"wrote {OUT_CSV.relative_to(REPO)}: {len(out)} rows, "
          f"{out.index.min():%Y-%m-%d} to {out.index.max():%Y-%m-%d}")
    print(f"wrote {REPORT.relative_to(REPO)}")


if __name__ == "__main__":
    main()
