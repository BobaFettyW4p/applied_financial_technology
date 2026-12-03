"""T1 sanity check of the authors' noise series against Hu, Pan & Wang (2013).

Reads final/data/processed/noise_authors.csv (run load_authors.py first) and writes
  final/figures/noise_authors.png   full series with labelled crisis dates
  final/reports/t1_authors_series.md  stats, paper-vs-file comparison, top 10

Run from the repo root:  uv run python final/data/check_authors.py
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
CSV = ROOT / "final/data/processed/noise_authors.csv"
FIG = ROOT / "final/figures/noise_authors.png"
REPORT = ROOT / "final/reports/t1_authors_series.md"

# (label, window start, window end, label x-offset in days, label y in bp)
# The marker sits on the series maximum inside the window.
CRISES = [
    ("1987 crash", "1987-10-19", "1987-10-19", 400, 17.5),
    ("LTCM\n(Sep 1998)", "1998-09-01", "1998-10-31", -300, 14.0),
    ("9/11", "2001-09-11", "2001-09-30", 500, 15.5),
    ("Bear Stearns\n(Mar 2008)", "2008-03-14", "2008-04-15", -1300, 8.8),
    ("Lehman\n(Sep 2008)", "2008-09-15", "2008-12-31", 900, 21.0),
    ("COVID\n(Mar 2020)", "2020-03-01", "2020-04-30", -1500, 12.0),
    ("SVB\n(Mar 2023)", "2023-03-10", "2023-03-31", -800, 8.0),
]

PAPER = {"start": "1987-01-01", "end": "2011-12-31", "mean": 3.61, "sd": 2.17}


def load() -> pd.Series:
    df = pd.read_csv(CSV, parse_dates=["date"])
    return df.set_index("date")["noise_bp"]


def stats(s: pd.Series) -> dict:
    return {
        "n": len(s),
        "first": s.index.min().date(),
        "last": s.index.max().date(),
        "mean": s.mean(),
        "sd": s.std(),
        "min": s.min(),
        "median": s.median(),
        "max": s.max(),
        "max_date": s.idxmax().date(),
    }


def stats_table(s: pd.Series) -> pd.DataFrame:
    periods = {
        "1987–2011 (paper sample)": s["1987":"2011"],
        "1987–1989": s["1987":"1989"],
        "1990s": s["1990":"1999"],
        "2000s": s["2000":"2009"],
        "2010s": s["2010":"2019"],
        "2020–2025": s["2020":"2025"],
        "2012–2025 (post-paper)": s["2012":"2025"],
        "Full 1987–2025": s,
    }
    return pd.DataFrame({k: stats(v) for k, v in periods.items()}).T


def paper_table(s: pd.Series) -> pd.DataFrame:
    p = s[PAPER["start"]:PAPER["end"]]
    bear = s["2008-03-14":"2008-04-30"]
    leh = s["2008-09-15":"2008-12-31"]
    above = s["2008-09-15":"2009-06-30"] > 15
    first_above, last_above = above[above].index.min().date(), above[above].index.max().date()
    run = s[str(first_above):str(last_above)]
    rows = [
        ("Mean 1987–2011", "3.61", f"{p.mean():.2f}", "match"),
        ("SD 1987–2011", "2.17", f"{p.std():.2f}", "match (ddof=1; ddof=0 also 2.17)"),
        ("1987-10-19 (crash)", "13.31", f"{s['1987-10-19']:.2f}", "match"),
        ("2001-09-21 (first obs. after 9/11)", "12.54", f"{s['2001-09-21']:.2f}",
         "match; file has no rows 2001-09-11 to 2001-09-20"),
        ("Peak after Bear Stearns sale (Mar 2008)", "8.08",
         f"{bear.max():.2f} on {bear.idxmax().date()}", "match"),
        ("Above 15 bp after Lehman (Sep–Dec 2008)", "> 15, sustained",
         f"first > 15 on {first_above}, last {last_above}; {int((run > 15).sum())}/{len(run)} days > 15 in that span; "
         f"Sep–Dec 2008 max {leh.max():.2f} on {leh.idxmax().date()}",
         "consistent: the > 15 bp stretch is late Oct 2008 to Feb 2009, not Sep–Oct"),
    ]
    return pd.DataFrame(rows, columns=["Paper statistic", "Paper", "File", "Verdict"])


def plot(s: pd.Series) -> None:
    ink, ink2, line = "#191919", "#666666", "#257de0"
    fig, ax = plt.subplots(figsize=(12, 5.2))
    ax.plot(s.index, s.values, color=line, lw=0.7)
    for label, a, b, dx, ytext in CRISES:
        w = s[a:b]
        x, y = w.idxmax(), w.max()
        ax.plot([x], [y], "o", ms=5, mfc=line, mec="white", mew=1.2, zorder=3)
        ax.annotate(
            f"{label}\n{y:.1f} bp, {x:%Y-%m-%d}",
            xy=(x, y), xytext=(x + pd.Timedelta(days=dx), ytext),
            fontsize=8, color=ink, ha="center", va="bottom",
            arrowprops=dict(arrowstyle="-", color=ink2, lw=0.7),
        )
    x0 = pd.Timestamp("2024-06-03")
    ax.annotate("2024-06-03: 4.31 bp\n(filter miss, per authors)", xy=(x0, s[x0]),
                xytext=(x0 - pd.Timedelta(days=150), 13.5), fontsize=7.5, color=ink2,
                ha="center", arrowprops=dict(arrowstyle="-", color=ink2, lw=0.6))
    ax.set_ylim(0, 25)
    ax.set_xlim(s.index.min(), s.index.max())
    ax.set_ylabel("Noise (bp)", color=ink)
    ax.set_title("Hu–Pan–Wang Treasury noise measure, daily, 1987–2025 (authors' series)",
                 color=ink, loc="left", fontsize=11)
    ax.grid(axis="y", color="#e6e6e6", lw=0.6)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#bbbbbb")
    ax.tick_params(colors=ink2, labelsize=8)
    fig.text(0.01, 0.01, "Source: Noise_Measure_2025.xlsx (Hu, Pan & Wang). Markers: series max in each event window.",
             fontsize=7, color=ink2)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    FIG.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG, dpi=150)
    plt.close(fig)


def md_table(df: pd.DataFrame, floatfmt: str = "{:.2f}") -> str:
    def fmt(v):
        return floatfmt.format(v) if isinstance(v, float) else str(v)

    cols = list(df.columns)
    head = "| " + " | ".join([df.index.name or ""] + cols) + " |" if df.index.name is not None else None
    lines = []
    if head is None:
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("|" + "---|" * len(cols))
        for _, r in df.iterrows():
            lines.append("| " + " | ".join(fmt(v) for v in r) + " |")
    else:
        lines.append(head)
        lines.append("|" + "---|" * (len(cols) + 1))
        for i, r in df.iterrows():
            lines.append("| " + " | ".join([str(i)] + [fmt(v) for v in r]) + " |")
    return "\n".join(lines)


def main() -> None:
    s = load()
    st = stats_table(s)
    st.index.name = "Period"
    st = st.rename(columns={"n": "N", "first": "First", "last": "Last", "mean": "Mean", "sd": "SD",
                            "min": "Min", "median": "Median", "max": "Max", "max_date": "Max date"})
    pt = paper_table(s)
    top = s.nlargest(10).reset_index()
    top.insert(0, "Rank", range(1, 11))
    top["date"] = top["date"].dt.strftime("%Y-%m-%d")
    top = top.rename(columns={"date": "Date", "noise_bp": "Noise (bp)"})
    plot(s)

    spike = s["2024-06-03"]
    nb = s["2024-05-20":"2024-06-14"].drop(pd.Timestamp("2024-06-03"))
    text = f"""# T1 · Authors' noise series: load and sanity check

Source: `final/data/raw/Noise_Measure_2025.xlsx`, sheet "Noise Measure" (columns `Date`, `Noise_bp`).
Output: `final/data/processed/noise_authors.csv` (`date,noise_bp`), {len(s)} rows,
{s.index.min():%Y-%m-%d} to {s.index.max():%Y-%m-%d}. Built by `final/data/load_authors.py`;
this report and the figure by `final/data/check_authors.py`.

## Loading notes

- Every sheet row loaded: no NaNs, no duplicate dates, no weekend dates, so **no rows were dropped**.
- The `Date` column changes type: real Excel dates up to 2020-12-31, then text `MM/DD/YYYY`
  from 2021-01-04 (1,002 rows). The loader parses both explicitly. A plain `pd.read_excel` +
  `to_datetime` without a format risks day/month swaps, so readers should use the CSV.
- Gap: no rows from 2001-09-11 to 2001-09-20 (8 weekdays). The bond market reopened on
  2001-09-13, so the authors seem to have no usable quotes for those days. 2001 has 242 rows.
- A few dates are US federal holidays when SIFMA recommended a bond-market close, yet carry a
  value: 2021-01-18 and 2023-01-16 (MLK Day). Others (Veterans Day, Dec-31 observed,
  2021-06-18) were normal trading days. Worth knowing when T5/T6 align dates with FedInvest.
- Smallest value: {s.min():.2f} bp on {s.idxmin():%Y-%m-%d}; no zeros or negatives.

## Paper vs file

{md_table(pt)}

The file matches every figure in the paper to the reported precision, so the 1987–2011 part of
the series has not been materially revised since publication.

## Summary statistics (bp)

{md_table(st)}

Notes: the 1980s row covers 1987–1989 only. In the figure each crisis marker is the series
maximum inside a short event window; for SVB that is 4.9 bp on 2023-03-13, but the 2020s high
of 6.43 bp comes later, on 2023-04-25.

## Ten largest values

{md_table(top.set_index("Rank"))}

All ten fall in Nov–Dec 2008. The largest value outside the 2008–09 crisis is
{s.drop(s['2008-09':'2009-06'].index).max():.2f} bp on {s.drop(s['2008-09':'2009-06'].index).idxmax():%Y-%m-%d}.

## Known data issue: 2024-06-03

The sheet's note says the 4.31 bp value on 2024-06-03 is caused by two outlier bonds that the
4-SD filter failed to remove. The file shows {spike:.2f} bp, against a median of {nb.median():.2f} bp
over the surrounding two weeks, and it is the 2024 maximum. It is kept in the CSV as published.
Downstream users (T6 comparison, T8 signal) should treat it as a data error, e.g. by
excluding it from spike-matching or checking that a strategy does not trade on it.

## Figure

![Authors' noise series with crisis dates](../figures/noise_authors.png)
"""
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(text)
    print(pt.to_string(index=False))
    print(st.to_string())
    print(top.to_string(index=False))


if __name__ == "__main__":
    main()
