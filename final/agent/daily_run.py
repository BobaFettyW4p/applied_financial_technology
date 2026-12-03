"""T11 · Daily run of the live noise-timed portfolio: noise -> signal -> allocation -> NAV -> state.json.

Pipeline (every run recomputes the whole live period from inception; it is cheap and it means a
late-arriving noise file correctly restates what follows from it):

1. Live noise (2026 on): T5's `noise_fedinvest.csv` if present; otherwise (and for any date it
   lacks) the noise engine `final.noise.noise.compute_noise` run on each FedInvest price file in
   `final/data/raw/fedinvest/` and `assignment_5/data/raw/history/`. Engine results are cached in
   `final/agent/data/noise_live.csv`, so each file is computed once.
2. Splice: the authors' series through 2025-12-31, ours (+ `splice.offset_bp`, 0 by default) from
   2026-01-02. The 36-month z-window therefore reaches back into the authors' data.
3. Monthly schedule (the FedInvest download is one file per month): the signal date is the last
   noise observation in each calendar month (the authors' month-end trading day through 2025; the
   month's last FedInvest file in 2026). z is computed on that monthly series over the trailing
   36 monthly samples; target w = 1 if z < k else 0 with T8's frozen k = 2.0. The trade is at the
   next trading day's close. A month with no file has no signal: no rebalance, the previous
   weight is held. No noise value is ever carried forward or invented. All of this is
   `strategy.build_monthly` (final/backtest/strategy.py), imported, so the live run and the
   backtest share one implementation. `w_market` on day d earns day d+1's return.
4. NAV: portfolio_d = portfolio_{d-1} * (1 + w_{d-1} rm_d + (1 - w_{d-1}) rf_d) - cost_d, with
   cost_d = cost_bp/1e4 * |w_d - w_{d-1}| * (pre-cost value on d). Market and rf accounts are buy
   and hold. Inception is funded at the scheduled weight with no entry cost.

Run from the repo root:
    uv run python final/agent/daily_run.py --backfill 2026-01-02   # rebuild from inception
    uv run python final/agent/daily_run.py                         # process new days since as_of
    uv run python final/agent/daily_run.py --upload local          # ...then upload to local R2

A rerun with the same inputs on the same day leaves state.json byte-for-byte unchanged.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from final.backtest import strategy  # noqa: E402

CONFIG = ROOT / "final/agent/daily_run_config.json"
FILE_RE = re.compile(r"securityprice_(\d{4}-\d{2}-\d{2})\.csv$")
CACHE_COLS = ["date", "noise_bp", "n_fit", "n_noise", "n_filtered", "price_field", "source_file"]


def load_config(path: Path = CONFIG) -> dict:
    """Config plus `params` for the rule. k must equal T8's frozen value (nothing is re-tuned)."""
    cfg = json.loads(Path(path).read_text())
    choice = json.loads((ROOT / "final/backtest/train_choice.json").read_text())
    frozen = choice["chosen"][cfg["strategy"]]["params"]
    if cfg["schedule"] != "monthly":
        raise SystemExit("daily_run implements the monthly live schedule only (see daily_run_config.json)")
    if cfg["k"] != frozen["k"]:
        raise SystemExit(f"config k = {cfg['k']} differs from the frozen T8 value {frozen['k']}")
    cfg["params"] = {"k": cfg["k"]}
    return cfg


def p(rel_path: str) -> Path:
    return ROOT / rel_path


# ---------------------------------------------------------------------------- noise


def price_files(cfg: dict, start: str) -> dict[str, Path]:
    """date -> price file for dates >= start. Earlier dirs in the config win on duplicates."""
    out: dict[str, Path] = {}
    for d in reversed(cfg["noise_sources"]["price_dirs"]):
        folder = p(d)
        if not folder.is_dir():
            continue
        for f in sorted(folder.glob("securityprice_*.csv")):
            m = FILE_RE.search(f.name)
            if m and m.group(1) >= start:
                out[m.group(1)] = f
    return dict(sorted(out.items()))


def update_cache(cfg: dict, start: str, recompute: bool = False, log=print) -> pd.DataFrame:
    """Run the noise engine on every price file not yet in the cache. Returns the cache."""
    from final.noise.noise import compute_noise

    cache_path = p(cfg["noise_sources"]["cache"])
    field = cfg["noise_sources"]["price_field"]
    if cache_path.exists() and not recompute:
        cache = pd.read_csv(cache_path, dtype={"date": str, "source_file": str})
    else:
        cache = pd.DataFrame(columns=CACHE_COLS)
    files = price_files(cfg, start)
    done = {(r.date, r.source_file) for r in cache.itertuples()}
    rows = []
    for d, f in files.items():
        rel = strategy.rel(f)
        if (d, rel) in done:
            continue
        res = compute_noise(f, d, price_field=field)
        rows.append({"date": d, "noise_bp": round(res["noise_bp"], 6), "n_fit": res["n_fit"],
                     "n_noise": res["n_noise"], "n_filtered": res["n_filtered"],
                     "price_field": res["price_field"], "source_file": rel})
        log(f"  noise {d}: {res['noise_bp']:.3f} bp ({rel})")
    if rows or not cache_path.exists():
        new = pd.DataFrame(rows, columns=CACHE_COLS)
        cache = new if cache.empty else pd.concat([cache, new], ignore_index=True)
        # One row per date, from the preferred source (the file price_files picked).
        pick = {d: strategy.rel(f) for d, f in files.items()}
        cache = cache[[pick.get(r.date, r.source_file) == r.source_file for r in cache.itertuples()]]
        cache = cache.sort_values("date").drop_duplicates("date", keep="last")
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache.to_csv(cache_path, index=False)
    return cache


def live_noise(cfg: dict, recompute: bool = False, log=print) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """Our noise observations (date-indexed, columns noise_bp, source). Second item: T5's full
    series (all dates) if the file exists, for measuring the splice overlap."""
    start = cfg["splice"]["ours_from"]
    t5_path = p(cfg["noise_sources"]["t5_csv"])
    t5 = None
    parts = []
    if t5_path.exists():
        t5 = pd.read_csv(t5_path, parse_dates=["date"]).set_index("date")["noise_bp"].dropna().sort_index()
        parts.append(pd.DataFrame({"noise_bp": t5[t5.index >= start], "source": strategy.rel(t5_path)}))
    cache = update_cache(cfg, start, recompute, log)
    c = cache.assign(date=pd.to_datetime(cache["date"])).set_index("date")
    c = c[c.index >= start]
    parts.append(pd.DataFrame({"noise_bp": c["noise_bp"].astype(float), "source": c["source_file"]}))
    ours = pd.concat(parts)
    ours = ours[~ours.index.duplicated(keep="first")].sort_index()  # T5's value wins on a date
    return ours, (t5.to_frame() if t5 is not None else None)


def overlap_stats(authors: pd.Series, t5: pd.DataFrame | None, cutoff: str) -> dict:
    """Level offset (ours - authors) on days both series have, up to the splice cutoff."""
    if t5 is None:
        return {"overlap_days": 0, "note": "no FedInvest noise dated on or before the cutoff yet "
                                           "(noise_fedinvest.csv absent); no adjustment measured"}
    a = authors[authors.index <= cutoff]
    both = pd.concat([a.rename("authors"), t5["noise_bp"].rename("ours")], axis=1, join="inner").dropna()
    if both.empty:
        return {"overlap_days": 0, "note": "noise_fedinvest.csv has no dates in the authors' range"}
    diff = both["ours"] - both["authors"]
    return {"overlap_days": int(len(both)), "first": both.index[0].strftime("%Y-%m-%d"),
            "last": both.index[-1].strftime("%Y-%m-%d"), "mean_diff_bp": round(float(diff.mean()), 4),
            "median_diff_bp": round(float(diff.median()), 4),
            "corr": round(float(both.corr().iloc[0, 1]), 4) if len(both) > 2 else None}


def splice(cfg: dict, authors: pd.Series, ours: pd.DataFrame) -> pd.Series:
    """Observation series (no fill): authors <= cutoff, ours + offset >= ours_from."""
    a = authors[authors.index <= cfg["splice"]["authors_through"]]
    o = ours["noise_bp"][ours.index >= cfg["splice"]["ours_from"]] + cfg["splice"]["offset_bp"]
    return pd.concat([a, o]).sort_index()


# ---------------------------------------------------------------------------- portfolio


def compute(cfg: dict, recompute_noise: bool = False, log=print) -> dict:
    """Everything the state needs, as frames. Pure function of the inputs on disk."""
    rets = strategy.load_returns(p(cfg["returns_csv"]))
    authors = strategy.load_noise(p(cfg["authors_csv"]))
    ours, t5 = live_noise(cfg, recompute_noise, log)
    obs = splice(cfg, authors, ours)
    W = cfg["window_months"]
    frame = strategy.build_monthly(cfg["strategy"], cfg["params"], obs, rets.index, W)
    signals = strategy.monthly_signals(obs, W)
    signals["w_target"] = strategy.target_from_z(cfg["strategy"], cfg["params"], signals["z"]).fillna(1.0)
    sched = strategy.monthly_schedule(signals.index, frame.index)
    signals["trade_date"] = sched.set_index("signal_date")["trade_date"].reindex(signals.index)
    src = ours["source"].reindex(signals.index)
    signals["source"] = src.where(src.notna(), "authors")

    inc = pd.Timestamp(cfg["inception"]["date"])
    live = frame[frame.index >= inc].copy()
    if live.empty or live.index[0] != inc:
        raise SystemExit(f"inception {inc.date()} is not a trading day in {cfg['returns_csv']}")
    r = rets.reindex(live.index)
    c = cfg["cost_bp_per_unit_turnover"] / 1e4
    w = live["w_market"].to_numpy()
    cap = float(cfg["inception"]["capital"])
    port, mkt, rf = [cap], [cap], [cap]
    trades = []
    if cfg.get("charge_inception_trade"):
        port[0] -= c * w[0] * cap
    for i in range(1, len(live)):
        gross = port[-1] * (1 + w[i - 1] * r["rm"].iloc[i] + (1 - w[i - 1]) * r["rf"].iloc[i])
        dw = abs(w[i] - w[i - 1])
        cost = c * dw * gross
        port.append(gross - cost)
        mkt.append(mkt[-1] * (1 + r["rm"].iloc[i]))
        rf.append(rf[-1] * (1 + r["rf"].iloc[i]))
        if dw > 1e-12:
            trades.append({"date": live.index[i].strftime("%Y-%m-%d"), "from_w": float(w[i - 1]),
                           "to_w": float(w[i]), "cost": round(cost, 2)})
    live["portfolio"], live["market"], live["rf"] = port, mkt, rf
    return {"live": live, "trades": trades, "sched": sched, "signals": signals, "obs": obs, "ours": ours, "t5": t5,
            "overlap": overlap_stats(authors, t5, cfg["splice"]["authors_through"]), "rets": rets}


def r2(x: float) -> float:
    return round(float(x), 2)


def r4(x: float) -> float:
    return round(float(x), 4)


def build_state(cfg: dict, as_of: str, recompute_noise: bool = False, log=print) -> dict:
    res = compute(cfg, recompute_noise, log)
    live, sched = res["live"], res["sched"]
    data_date = live.index[-1]
    last = live.iloc[-1]
    ds = lambda t: pd.Timestamp(t).strftime("%Y-%m-%d")  # noqa: E731

    inc = live.index[0]
    signals = res["signals"][res["signals"].index <= data_date]
    trade_dates = sched["trade_date"][sched["trade_date"] <= data_date]
    # Signals from the one that set the inception weight (Dec 2025, traded on 2026-01-02) onward.
    first_sig = signals.index[signals.index < inc][-1] if (signals.index < inc).any() else signals.index[0]
    hist = signals[signals.index >= first_sig]
    cur = signals.iloc[-1]

    # Month-by-month coverage of the live period: a FedInvest file (our noise) or not.
    ours = res["ours"]
    ours_live = ours[(ours.index >= inc) & (ours.index <= data_date)]
    months = []
    for m in pd.period_range(inc.to_period("M"), data_date.to_period("M"), freq="M"):
        in_m = ours_live[ours_live.index.to_period("M") == m]
        month_over = m < data_date.to_period("M")
        if len(in_m):
            d = in_m.index[-1]
            tr = signals["trade_date"].get(d)
            months.append({"month": str(m), "status": "file", "signal_date": ds(d), "files_in_month": int(len(in_m)),
                           "noise_bp": r4(signals.loc[d, "noise_bp"]), "z": r4(signals.loc[d, "z"]),
                           "trade_date": ds(tr) if pd.notna(tr) else None, "source": in_m["source"].iloc[-1]})
        else:
            months.append({"month": str(m), "status": "missing" if month_over else "open",
                           "signal_date": None, "note": "no FedInvest file: no rebalance, previous weight held"
                           if month_over else "month not over and no file yet"})
    n_file = sum(m["status"] == "file" for m in months)
    n_missing = sum(m["status"] == "missing" for m in months)
    coverage = {
        "schedule": "monthly",
        "months": len(months),
        "months_with_file": n_file,
        "months_missing": n_missing,
        "months_open": len(months) - n_file - n_missing,
        "monthly": months,
        "daily_files_in_live_period": int(len(ours_live)),
        "noise_sources": sorted({re.sub(r"/securityprice_.*", "/", s) for s in ours_live["source"]}),
        "splice": {"authors_through": cfg["splice"]["authors_through"], "ours_from": cfg["splice"]["ours_from"],
                   "offset_bp": cfg["splice"]["offset_bp"], **res["overlap"]},
    }
    ret_p = last["portfolio"] / live["portfolio"].iloc[0] - 1
    ret_m = last["market"] / live["market"].iloc[0] - 1
    have = ", ".join(m["month"] for m in months if m["status"] == "file") or "none"
    gone = ", ".join(m["month"] for m in months if m["status"] == "missing") or "none"
    note = (f"Real output of final/agent/daily_run.py (T11), not a stub. Monthly schedule. Months with a "
            f"FedInvest file (a real signal): {have}. Months with no file (no rebalance, weight held): {gone}. "
            f"The weight held from inception until the first 2026 signal comes from the authors' 2025-12-31 "
            f"noise. Splice offset {cfg['splice']['offset_bp']} bp "
            f"({'overlap ' + str(res['overlap']['overlap_days']) + ' days' if res['overlap']['overlap_days'] else 'no overlap measured yet'}). "
            f"Results will be restated if missing months' files are added.")
    state = {
        "note": note,
        "as_of": as_of,
        "data_date": ds(data_date),
        "strategy": cfg["strategy"],
        "schedule": cfg["schedule"],
        "rule": {"name": cfg["strategy"], "w_market": "1 if z < k else 0", "k": cfg["k"],
                 "window_months": cfg["window_months"], "schedule": cfg["schedule"],
                 "timing": "signal = last FedInvest price date of each month (month-end trading day for the "
                           "authors' series); z over the trailing 36 monthly samples; trade at the next trading "
                           "day's close; a month with no file means no rebalance; w on day d earns day d+1's return",
                 "cost_bp_per_unit_turnover": cfg["cost_bp_per_unit_turnover"],
                 "source": "final/backtest/strategy.py build_monthly, k frozen in final/backtest/train_choice.json"},
        "inception": {"date": cfg["inception"]["date"], "capital": cfg["inception"]["capital"]},
        "w_market": float(last["w_market"]),
        "last_rebalance": ds(trade_dates.iloc[-1]) if len(trade_dates) else None,
        "signal": {"date": ds(signals.index[-1]), "noise_bp": r4(cur["noise_bp"]), "z": r4(cur["z"]),
                   "threshold": float(cfg["k"]), "w_target": float(cur["w_target"]),
                   "trade_date": ds(cur["trade_date"]) if pd.notna(cur["trade_date"]) else None,
                   "source": cur["source"]},
        "performance": {"portfolio_return": round(float(ret_p), 6), "market_return": round(float(ret_m), 6),
                        "rf_return": round(float(last["rf"] / live["rf"].iloc[0] - 1), 6)},
        "data_coverage": coverage,
        "nav": [{"date": ds(d), "portfolio": r2(row.portfolio), "market": r2(row.market), "rf": r2(row.rf)}
                for d, row in live.iterrows()],
        "trades": res["trades"],
        "signal_history": [
            {"date": ds(d), "noise_bp": r4(row.noise_bp), "z": r4(row.z), "w_target": float(row.w_target),
             "trade_date": ds(row.trade_date) if pd.notna(row.trade_date) else None, "source": row.source}
            for d, row in hist.iterrows()],
    }
    return state


def dumps(state: dict) -> str:
    return json.dumps(state, indent=1) + "\n"


# ---------------------------------------------------------------------------- cli


def run(argv=None, log=print) -> dict:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backfill", metavar="DATE", help="rebuild from inception (must equal the configured "
                    "inception date, normally 2026-01-02), ignoring any existing state")
    ap.add_argument("--as-of", default=date.today().isoformat(), help="run date stamped in the state (default today)")
    ap.add_argument("--config", type=Path, default=CONFIG)
    ap.add_argument("--state", type=Path, help="output path (default from config)")
    ap.add_argument("--recompute-noise", action="store_true", help="ignore the noise cache")
    ap.add_argument("--upload", choices=["local", "remote"], help="then upload with final/agent/scripts/upload_state.mjs")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    out = args.state or p(cfg["state_path"])
    old = out.read_text() if out.exists() else None
    if args.backfill:
        if args.backfill != cfg["inception"]["date"]:
            raise SystemExit(f"--backfill {args.backfill}: the live portfolio's inception is "
                             f"{cfg['inception']['date']} (daily_run_config.json); change it there first")
        log(f"backfill from {args.backfill}")
    elif old is None:
        raise SystemExit(f"{out} does not exist; run with --backfill {cfg['inception']['date']} first")
    else:
        prev = json.loads(old)
        log(f"existing state: as_of {prev['as_of']}, data_date {prev['data_date']}; processing new days")

    state = build_state(cfg, args.as_of, args.recompute_noise, log)
    text = dumps(state)
    result = {"changed": text != old, "state": state, "path": out}
    if old is not None and not args.backfill:
        prev = json.loads(old)
        prev_nav = {r["date"]: r for r in prev["nav"]}
        restated = sum(1 for r in state["nav"] if r["date"] in prev_nav and prev_nav[r["date"]] != r)
        added = sum(1 for r in state["nav"] if r["date"] not in prev_nav)
        log(f"new days: {added}; restated days: {restated}"
            + (" (a new or changed noise file moved a past signal)" if restated else ""))
        result.update(added=added, restated=restated)
    if result["changed"]:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        log(f"wrote {strategy.rel(out)}")
    else:
        log(f"no change: {strategy.rel(out)} already up to date")
    cov = state["data_coverage"]
    log(f"data_date {state['data_date']}  w_market {state['w_market']}  last_rebalance {state['last_rebalance']}  "
        f"signal {state['signal']['date']}: z {state['signal']['z']} (k {state['signal']['threshold']})")
    log(f"return to date: portfolio {state['performance']['portfolio_return']:.2%}, "
        f"market {state['performance']['market_return']:.2%}; trades {len(state['trades'])}")
    log(f"coverage: {cov['months_with_file']}/{cov['months']} months with a FedInvest file, "
        f"{cov['months_missing']} missing, {cov['months_open']} open")

    if args.upload:
        agent = ROOT / "final/agent"
        cmd = ["node", "scripts/upload_state.mjs", f"--{args.upload}", str(out.resolve())]
        log("running " + " ".join(cmd))
        subprocess.run(cmd, cwd=agent, check=True)
    return result


if __name__ == "__main__":
    run()
