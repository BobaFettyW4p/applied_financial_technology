"""T3: sensitivity of the noise value to method choices, one change at a time.

Runs compute_noise for each variant on 2026-11-09 and seven history days and writes
final/data/processed/t3_sensitivity.csv (one row per variant x day).

    uv run python -m final.noise.sensitivity
"""

from __future__ import annotations

import argparse
import csv
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from final.noise.noise import ROOT, compute_noise

RAW = ROOT / "assignment_5" / "data" / "raw"
DAYS = {
    "2026-08-24": RAW / "history" / "securityprice_2026-08-24.csv",
    "2026-09-21": RAW / "history" / "securityprice_2026-09-21.csv",
    "2026-10-01": RAW / "history" / "securityprice_2026-10-01.csv",
    "2026-10-13": RAW / "history" / "securityprice_2026-10-13.csv",
    "2026-10-14": RAW / "history" / "securityprice_2026-10-14.csv",
    "2026-10-20": RAW / "history" / "securityprice_2026-10-20.csv",
    "2026-11-09": RAW / "securityprice.csv",
    "2026-11-19": RAW / "history" / "securityprice_2026-11-19.csv",
}

# (group, variant id, label, compute_noise kwargs). The first one is the spec default.
VARIANTS = [
    ("default", "default", "Spec default: mid; 4 sd one pass; bills in; fit 1m-10y; 1/D; NSS; noise 1-10y", {}),
    ("1 price", "price_eod", "End-of-day price", {"price_field": "end_of_day"}),
    ("1 price", "price_sell", "Sell price", {"price_field": "sell"}),
    ("1 price", "price_buy", "Buy price", {"price_field": "buy"}),
    ("1 price", "require_mid", "Drop notes/bonds without a buy/sell mid", {"require_mid": True}),
    ("2 filter", "filter_refit", "4 sd, refit after removing outliers", {"refit_after_filter": True}),
    ("2 filter", "filter_iterate", "4 sd, refit and re-filter until stable",
     {"refit_after_filter": "iterate"}),
    ("2 filter", "filter_none", "No outlier filter", {"filter_sd": None}),
    ("2 filter", "filter_3sd", "3 sd cut-off", {"filter_sd": 3.0}),
    ("2 filter", "filter_6sd", "6 sd cut-off", {"filter_sd": 6.0}),
    ("3 fit set", "fit_no_bills", "Fit set without bills", {"include_bills": False}),
    ("3 fit set", "fit_to_30y", "Fit set 1m-30y", {"fit_max": 30.0}),
    ("4 weighting", "w_none", "Unweighted price errors", {"weighting": "none"}),
    ("4 weighting", "w_yield", "Fit in yield space", {"weighting": "yield"}),
    ("5 model", "model_ns", "Nelson-Siegel", {"model": "ns"}),
    ("6 noise set", "noise_2_10", "Noise set 2-10y", {"noise_min": 2.0}),
    ("6 noise set", "noise_ex_otr", "Noise set excl. on-the-run", {"exclude_on_the_run": True}),
    # Not single changes: the candidate production settings, for T5/T6.
    ("7 combined", "mid_refit", "require_mid + refit once",
     {"require_mid": True, "refit_after_filter": True}),
    ("7 combined", "mid_iterate", "require_mid + refit and re-filter until stable",
     {"require_mid": True, "refit_after_filter": "iterate"}),
]


def _run(job):
    day, path, vid, kwargs = job
    r = compute_noise(path, day, **kwargs)
    p = r["params"]
    return {"date": day, "variant": vid, "noise_bp": r["noise_bp"], "n_fit": r["n_fit"],
            "n_noise": r["n_noise"], "n_filtered": r["n_filtered"],
            "error_sd_bp": r["error_sd_bp"], **{k: p[k] for k in p}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path,
                    default=ROOT / "final" / "data" / "processed" / "t3_sensitivity.csv")
    args = ap.parse_args(argv)
    jobs = [(d, p, vid, kw) for d, p in DAYS.items() for _, vid, _, kw in VARIANTS]
    with ProcessPoolExecutor() as ex:
        res = list(ex.map(_run, jobs))
    base = {r["date"]: r["noise_bp"] for r in res if r["variant"] == "default"}
    meta = {vid: (g, label) for g, vid, label, _ in VARIANTS}
    fields = ["date", "group", "variant", "label", "noise_bp", "diff_bp", "diff_pct",
              "n_fit", "n_noise", "n_filtered", "error_sd_bp",
              "b0", "b1", "b2", "b3", "tau1", "tau2"]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in res:
            g, label = meta[r["variant"]]
            d = r["noise_bp"] - base[r["date"]]
            w.writerow({**r, "group": g, "label": label, "noise_bp": f"{r['noise_bp']:.4f}",
                        "diff_bp": f"{d:+.4f}", "diff_pct": f"{100 * d / base[r['date']]:+.1f}",
                        "error_sd_bp": f"{r['error_sd_bp']:.4f}",
                        **{k: f"{r[k]:.6g}" for k in ("b0", "b1", "b2", "b3", "tau1", "tau2")}})
    # Pivot to the console.
    days = list(DAYS)
    by = {(r["variant"], r["date"]): r for r in res}
    print(f"{'variant':<14}" + "".join(f"{d[5:]:>8}" for d in days) + f"{'mean d':>9}")
    for _, vid, _, _ in VARIANTS:
        vals = [by[vid, d]["noise_bp"] for d in days]
        md = sum(v - base[d] for v, d in zip(vals, days)) / len(days)
        print(f"{vid:<14}" + "".join(f"{v:8.3f}" for v in vals) + f"{md:+9.3f}")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
