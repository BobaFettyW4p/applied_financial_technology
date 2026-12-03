"""Figure in the style of Hu, Pan & Wang (2013) Fig. 1: one day's 1-10y Treasury yields
against the fitted NSS curve, with filtered bonds marked.

    uv run python -m final.noise.plot_noise_fit \
        --json final/data/processed/noise_day_2026-11-09.json \
        --out final/figures/noise_fit_2026-11-09.png
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from final.noise.noise import nss_zero, par_yield  # noqa: E402

NOTE, BOND, CURVE, ZERO, FLAG = "#257de0", "#f47230", "#1f1f1f", "#9c9c9c", "#c0392b"


def plot(res: dict, out: Path):
    p = res["params"]
    params = (p["b0"], p["b1"], p["b2"], p["b3"], p["tau1"], p["tau2"])
    bonds = [b for b in res["bonds"] if b["in_noise"]]
    fig, ax = plt.subplots(figsize=(9, 5.2), dpi=150)
    t = np.linspace(1, 10, 200)
    ax.plot(t, [par_yield(x, params) * 100 for x in t], color=CURVE, lw=2,
            label="Fitted NSS par curve", zorder=2)
    zc = 2 * np.expm1(nss_zero(t, *params) / 2) * 100  # zero rate, semiannual
    ax.plot(t, zc, color=ZERO, lw=1.5, ls="--", label="Fitted NSS zero curve (s.a.)", zorder=1)
    for kind, color in (("Note", NOTE), ("Bond", BOND)):
        pts = [b for b in bonds if b["type"] == kind and not b["filtered"]]
        ax.scatter([b["years"] for b in pts], [b["market_ytm"] for b in pts], s=18,
                   color=color, edgecolor="white", linewidth=0.6, zorder=3,
                   label=f"{kind}s, market YTM")
    bad = [b for b in bonds if b["filtered"]]
    if bad:
        ax.scatter([b["years"] for b in bad], [b["market_ytm"] for b in bad], s=70,
                   marker="x", color=FLAG, linewidth=2, zorder=4,
                   label="Filtered (|error| > 4 sd)")
        for b in bad:
            ax.annotate(f"{b['cusip']} {b['coupon']:g}% {b['maturity'][:7]}\n"
                        f"{b['error_bp']:+.1f} bp", (b["years"], b["market_ytm"]),
                        textcoords="offset points", xytext=(8, -22), fontsize=8,
                        color="#444444")
    ax.set_xlabel("Years to maturity")
    ax.set_ylabel("Yield (%, semiannual bond-equivalent)")
    ax.set_title(f"Treasury notes and bonds, {res['date']}: N = {res['n_noise']} "
                 f"(fit set {res['n_fit']}), noise = {res['noise_bp']:.2f} bp")
    ax.grid(color="#e6e6e6", lw=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.set_xlim(0.8, 10.2)
    ax.legend(frameon=False, fontsize=9, loc="best")
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out)
    plt.close(fig)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)
    plot(json.loads(a.json.read_text()), a.out)
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
