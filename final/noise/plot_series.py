"""Plot the FedInvest noise series (T5).

    uv run python -m final.noise.plot_series
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from final.noise.noise import ROOT  # noqa: E402

PROCESSED = ROOT / "final" / "data" / "processed"
BLUE, TEXT, TEXT2, GRID = "#257de0", "#191919", "#666666", "#e6e6e6"


def plot(series_csv: Path, failures_csv: Path, out: Path) -> Path:
    s = pd.read_csv(series_csv, parse_dates=["date"])
    f = (pd.read_csv(failures_csv, parse_dates=["date"]) if failures_csv.exists()
         else pd.DataFrame(columns=["date", "status"]))
    fig, ax = plt.subplots(figsize=(10, 4.2), dpi=150)
    ax.plot(s["date"], s["noise_bp"], color=BLUE, lw=2, marker="o", ms=4,
            markeredgecolor="white", markeredgewidth=1, zorder=3)
    for _, r in f.iterrows():
        ax.axvline(r["date"], color=TEXT2, lw=1, ls=":", zorder=1)
        ax.annotate(f"{r['date']:%b %d}: {r['status']}", (r["date"], 1), xycoords=("data", "axes fraction"),
                    xytext=(-4, -4), textcoords="offset points", ha="right", va="top",
                    fontsize=8, color=TEXT2)
    top = s.nlargest(2, "noise_bp")
    for _, r in top.iterrows():
        ax.annotate(f"{r['noise_bp']:.2f}", (r["date"], r["noise_bp"]), xytext=(6, 0),
                    textcoords="offset points", va="center", fontsize=8, color=TEXT)
    mean = s["noise_bp"].mean()
    ax.axhline(mean, color=TEXT2, lw=1, ls="--", zorder=2)
    ax.annotate(f"mean {mean:.2f} bp", (s["date"].iloc[0], mean), xytext=(0, 4),
                textcoords="offset points", fontsize=8, color=TEXT2)
    ax.set_ylim(0, max(3.0, s["noise_bp"].max() * 1.1))
    ax.set_ylabel("noise (bp)", color=TEXT)
    ax.set_title(f"Hu-Pan-Wang noise from FedInvest prices, {s['date'].min():%b %d} - "
                 f"{s['date'].max():%b %d, %Y} ({len(s)} days, mid prices)",
                 loc="left", fontsize=11, color=TEXT)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
    ax.grid(axis="y", color=GRID, lw=0.8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(TEXT2)
    ax.tick_params(colors=TEXT2, labelsize=8)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out)
    plt.close(fig)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--series", type=Path, default=PROCESSED / "noise_fedinvest.csv")
    ap.add_argument("--failures", type=Path, default=PROCESSED / "noise_fedinvest_failures.csv")
    ap.add_argument("--out", type=Path, default=ROOT / "final" / "figures" / "noise_fedinvest.png")
    args = ap.parse_args(argv)
    print(f"wrote {plot(args.series, args.failures, args.out)}")


if __name__ == "__main__":
    main()
