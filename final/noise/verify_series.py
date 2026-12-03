"""T6 · Verify our FedInvest noise series against the authors' (Hu-Pan-Wang) series.

    uv run python -m final.noise.verify_series
Writes final/figures/t6_scatter.png, t6_overlay.png and final/data/processed/t6_stats.json.
"""
from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from final.noise.noise import ROOT  # noqa: E402

P = ROOT / "final/data/processed"
F = ROOT / "final/figures"
EVENTS = {"GFC": ("2008-09-01", "2009-03-31"), "Mar 2020": ("2020-03-01", "2020-04-30"),
          "Mar 2023": ("2023-03-01", "2023-04-15"), "Apr 2025": ("2025-04-01", "2025-04-30")}


def load():
    a = pd.read_csv(P / "noise_authors.csv", parse_dates=["date"]).set_index("date")["noise_bp"]
    o = pd.read_csv(P / "noise_fedinvest.csv", parse_dates=["date"]).set_index("date")["noise_bp"]
    b = pd.concat([a.rename("authors"), o.rename("ours")], axis=1, join="inner").dropna()
    return a, o, b[b.index <= "2025-12-31"]


def stats(a, o, b):
    d = b["ours"] - b["authors"]
    out = {"n": int(len(b)), "first": str(b.index[0].date()), "last": str(b.index[-1].date()),
           "level_corr": float(b.corr().iloc[0, 1]), "spearman": float(b.corr(method="spearman").iloc[0, 1]),
           "change_corr": float(b.diff().corr().iloc[0, 1]),
           "mean_diff_bp": float(d.mean()), "median_diff_bp": float(d.median()),
           "median_ratio": float((b["ours"] / b["authors"]).median()),
           "slope": float(np.polyfit(b["authors"], b["ours"], 1)[0]), "events": {}, "by_year": {}}
    calm = b[b["authors"] < b["authors"].quantile(0.75)]
    out["calm_median_diff_bp"] = float((calm["ours"] - calm["authors"]).median())
    out["recent_2023_25_median_diff_bp"] = float(d[d.index >= "2023-01-01"].median())
    for k, (s, e) in EVENTS.items():
        w = b[(b.index >= s) & (b.index <= e)]
        if len(w) >= 1:
            out["events"][k] = {"n": int(len(w)), "authors_peak_date": str(w["authors"].idxmax().date()),
                                "ours_peak_date": str(w["ours"].idxmax().date()),
                                "authors_peak": float(w["authors"].max()), "ours_peak": float(w["ours"].max())}
    for y, g in b.groupby(b.index.year):
        if len(g) > 2:
            out["by_year"][int(y)] = {"n": int(len(g)), "mean_diff_bp": float((g.ours - g.authors).mean()),
                                      "corr": float(g.corr().iloc[0, 1])}
    return out


def plots(a, o, b):
    F.mkdir(exist_ok=True)
    fig, ax = plt.subplots(figsize=(5.2, 5), dpi=150)
    ax.scatter(b["authors"], b["ours"], s=12, color="#257de0", alpha=.7)
    m = max(b.max())
    ax.plot([0, m], [0, m], color="#666", lw=1, ls="--")
    ax.set_xlabel("Authors' noise (bp)"); ax.set_ylabel("Our FedInvest noise (bp)")
    ax.set_title("Same dates, 2008-2025")
    fig.tight_layout(); fig.savefig(F / "t6_scatter.png"); plt.close(fig)
    fig, ax = plt.subplots(figsize=(10, 4), dpi=150)
    aa = a[(a.index >= "2008-09-01") & (a.index <= "2025-12-31")]
    ax.plot(aa.index, aa, color="#c9c9c9", lw=1, label="Authors (daily)")
    ax.plot(b.index, b["ours"], color="#257de0", lw=1.6, marker="o", ms=3, label="Ours (FedInvest sample)")
    ax.set_ylabel("Noise (bp)"); ax.legend(frameon=False)
    fig.tight_layout(); fig.savefig(F / "t6_overlay.png"); plt.close(fig)


if __name__ == "__main__":
    a, o, b = load()
    s = stats(a, o, b)
    plots(a, o, b)
    (P / "t6_stats.json").write_text(json.dumps(s, indent=1))
    print(json.dumps(s, indent=1))
