"""T8 · Allocation between the market (rm) and T-bills (rf) driven by Treasury noise.

Signal (computed at close t from data <= t only):
    z_t = (noise_t - mean(noise_{t-W+1..t})) / sd(noise_{t-W+1..t}),  W in {252, 756}, min periods W.

Pre-registered rules (target weight in the market):
    binary        w = 1 if z < k else 0
    linear        w = 1 for z <= k1, 0 for z >= k2, linear in between
    change        w = 0 if the 20-day change in noise exceeds its trailing W-day 95th percentile, else 1
    buy_and_hold  w = 1 always (benchmark)

Schedule (PLAN.md): the signal is read at Wednesday's close (or the last trading day before it
if Wednesday is a holiday) and traded at the next trading day's close. `w_market` on row d is the
weight held over day d+1's return; it changes only on trade days and is held in between. Before
the signal has a full window the strategy holds the market (w = 1).

Parameters are chosen on 1987-2005 only (Sharpe of excess returns at 0 cost) and frozen in
`train_choice.json`. Later runs reuse the frozen choice unless `--retrain` is given, so a different
noise series (e.g. the FedInvest splice for 2026) can be passed with `--noise` without re-tuning.

Run from the repo root:
    uv run python final/backtest/strategy.py                    # weights from frozen choice (trains if none)
    uv run python final/backtest/strategy.py --retrain          # redo the 1987-2005 grid
    uv run python final/backtest/strategy.py --noise other.csv --out some/dir
    uv run python final/backtest/strategy.py --schedule monthly --out some/dir   # monthly variant (T11)

Monthly variant (`build_monthly`, used by the live run in final/agent/daily_run.py): signal at the
last noise observation of each month, z over the trailing 36 monthly samples, frozen k, trade at
the next trading day's close. See the "monthly variant" section below.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
NOISE_CSV = ROOT / "final/data/processed/noise_authors.csv"
RETURNS_CSV = ROOT / "final/data/processed/returns.csv"
OUT_DIR = ROOT / "final/backtest"
FIG = ROOT / "final/figures/t8_equity_preview.png"

WINDOWS = (252, 756)
K_GRID = (0.5, 1.0, 1.5, 2.0, 2.5)
K12_GRID = ((0.5, 1.5), (1.0, 2.0), (1.0, 2.5), (1.5, 3.0))
CHANGE_LAG = 20
CHANGE_Q = 0.95
TRAIN = ("1987-01-01", "2005-12-31")
TEST = ("2006-01-01", "2025-12-31")
RULES = ("binary", "linear", "change")
ANN = 252


# ---------------------------------------------------------------------------- data


def rel(p: Path) -> str:
    p = Path(p).resolve()
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


def load_returns(path: Path = RETURNS_CSV) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["date"]).set_index("date").sort_index()
    return df[["rm", "rf"]]


def load_noise(path: Path = NOISE_CSV) -> pd.Series:
    df = pd.read_csv(path, parse_dates=["date"])
    s = df.set_index("date")["noise_bp"].astype(float).sort_index()
    return s[~s.index.duplicated(keep="last")].dropna()


def align_noise(noise: pd.Series, calendar: pd.DatetimeIndex) -> pd.Series:
    """As-of join: on each calendar date, the last noise value dated on or before it.

    Calendar dates after the last noise date are dropped (no stale extrapolation)."""
    cal = calendar[(calendar >= noise.index[0]) & (calendar <= noise.index[-1])]
    left = pd.DataFrame({"date": cal})
    right = noise.rename("noise_bp").reset_index().rename(columns={"index": "date"})
    right.columns = ["date", "noise_bp"]
    out = pd.merge_asof(left, right, on="date", direction="backward")
    return out.set_index("date")["noise_bp"]


# ---------------------------------------------------------------------------- signal


def zscore(noise: pd.Series, window: int) -> pd.Series:
    """z_t from the window of `window` trading days ending at t (inclusive), sample sd."""
    roll = noise.rolling(window, min_periods=window)
    return (noise - roll.mean()) / roll.std(ddof=1)


def change_flag(noise: pd.Series, window: int) -> pd.Series:
    """True when the 20-day change exceeds its trailing W-day 95th percentile (window ends at t).
    NaN until both are defined."""
    d = noise - noise.shift(CHANGE_LAG)
    q = d.rolling(window, min_periods=window).quantile(CHANGE_Q)
    flag = (d > q).astype(float)
    return flag.where(q.notna())


def target_weight(rule: str, params: dict, noise: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Daily target weight (as if read at each close) and the z used. NaN where undefined."""
    W = params.get("W", WINDOWS[0])
    z = zscore(noise, W)
    if rule == "buy_and_hold":
        return pd.Series(1.0, index=noise.index), z
    if rule == "binary":
        w = (z < params["k"]).astype(float)
    elif rule == "linear":
        k1, k2 = params["k1"], params["k2"]
        w = ((k2 - z) / (k2 - k1)).clip(0.0, 1.0)
    elif rule == "change":
        w = 1.0 - change_flag(noise, W)
    else:
        raise ValueError(rule)
    undefined = z.isna() if rule != "change" else change_flag(noise, W).isna()
    return w.where(~undefined), z


# ---------------------------------------------------------------------------- schedule


def schedule(calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """One row per week: signal date (Wednesday close, or the last trading day before it) and
    trade date (next trading day after the signal date)."""
    cal = pd.DatetimeIndex(calendar).sort_values()
    first_wed = cal[0] + pd.Timedelta(days=(2 - cal[0].weekday()) % 7)
    weds = pd.date_range(first_wed, cal[-1], freq="7D")
    pos = cal.searchsorted(weds, side="right") - 1  # last trading day <= Wednesday
    rows = []
    for wed, p in zip(weds, pos):
        if p < 0 or p + 1 >= len(cal):
            continue
        sig = cal[p]
        if sig <= wed - pd.Timedelta(days=7):  # whole week closed: no signal this week
            continue
        rows.append((sig, cal[p + 1]))
    df = pd.DataFrame(rows, columns=["signal_date", "trade_date"]).drop_duplicates("signal_date")
    return df.reset_index(drop=True)


def scheduled_weights(target: pd.Series, sched: pd.DataFrame | None = None) -> pd.Series:
    """w_market per calendar row: the target read at each signal date is set on the trade date and
    held until the next trade. Undefined targets (warm-up) mean hold the market (w = 1)."""
    cal = target.index
    if sched is None:
        sched = schedule(cal)
    tgt = target.reindex(sched["signal_date"]).to_numpy()
    w = pd.Series(np.nan, index=cal)
    w.loc[pd.DatetimeIndex(sched["trade_date"])] = tgt
    w.iloc[0] = 1.0 if np.isnan(w.iloc[0]) else w.iloc[0]
    # NaN target on a trade day = warm-up -> market
    trade_idx = pd.DatetimeIndex(sched["trade_date"])
    w.loc[trade_idx] = w.loc[trade_idx].fillna(1.0)
    return w.ffill()


def build(rule: str, params: dict, noise_aligned: pd.Series) -> pd.DataFrame:
    target, z = target_weight(rule, params, noise_aligned)
    w = scheduled_weights(target)
    return pd.DataFrame({"noise_bp": noise_aligned, "z": z, "w_market": w})


# ---------------------------------------------------------------------------- monthly variant
#
# For the live period the FedInvest download is one file per month, so the live rule (T11) is a
# monthly version of the frozen rules. Nothing is re-tuned: k (or k1, k2) is T8's frozen value and the
# 36-month window stands in for W = 756 trading days.
#   signal date: the last noise observation date in each calendar month (for the authors' daily series,
#                the month's last trading day; live, the date of that month's last FedInvest file)
#   z:           over the monthly samples only, trailing `window_months` observations incl. the current
#                one, sample sd, min periods = window. Months with no observation are skipped, not filled.
#   trade date:  the first calendar (trading) day strictly after the signal date; the weight is held
#                until the next trade. A month with no observation means no rebalance that month.

MONTHLY_WINDOW = 36
WEEKLY_WINDOW = 151  # round(756 / 5): the frozen W = 756 trading days in weekly samples


def monthly_signals(noise_obs: pd.Series, window_months: int = MONTHLY_WINDOW) -> pd.DataFrame:
    """One row per month with an observation: index = signal date, columns noise_bp, z."""
    s = noise_obs.dropna().sort_index()
    s = s[~s.index.duplicated(keep="last")]
    last = s.groupby(s.index.to_period("M")).tail(1)
    roll = last.rolling(window_months, min_periods=window_months)
    z = (last - roll.mean()) / roll.std(ddof=1)
    return pd.DataFrame({"noise_bp": last, "z": z})


def weekly_signals(noise_obs: pd.Series, calendar: pd.DatetimeIndex, window_weeks: int = WEEKLY_WINDOW) -> pd.DataFrame:
    """Weekly-sampled signals for the live run: one row per weekly signal date (`schedule`'s Wednesday
    close, or the last trading day before it) that has a noise observation dated exactly then.
    z over the trailing `window_weeks` weekly samples (incl. current), sample sd, min periods = window.
    Weeks with no observation are skipped, never filled."""
    cal = pd.DatetimeIndex(calendar).sort_values()
    sd = pd.DatetimeIndex(schedule(cal)["signal_date"])
    s = noise_obs.dropna().sort_index()
    s = s[~s.index.duplicated(keep="last")]
    w = s[s.index.isin(sd)]
    roll = w.rolling(window_weeks, min_periods=window_weeks)
    z = (w - roll.mean()) / roll.std(ddof=1)
    return pd.DataFrame({"noise_bp": w, "z": z, "mean_bp": roll.mean(), "sd_bp": roll.std(ddof=1)})


def target_from_z(rule: str, params: dict, z: pd.Series) -> pd.Series:
    """Target market weight from z for the z-based rules (NaN where z is undefined)."""
    if rule == "buy_and_hold":
        return pd.Series(1.0, index=z.index)
    if rule == "binary":
        w = (z < params["k"]).astype(float)
    elif rule == "linear":
        k1, k2 = params["k1"], params["k2"]
        w = ((k2 - z) / (k2 - k1)).clip(0.0, 1.0)
    else:
        raise ValueError(f"rule {rule!r} has no monthly variant (z-based rules only)")
    return w.where(z.notna())


def monthly_schedule(signal_dates: pd.DatetimeIndex, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """signal_date -> trade_date (first calendar day strictly after it). Signals with no later
    calendar day yet are dropped (not traded yet)."""
    cal = pd.DatetimeIndex(calendar).sort_values()
    sig = pd.DatetimeIndex(signal_dates).sort_values()
    pos = cal.searchsorted(sig, side="right")
    ok = pos < len(cal)
    df = pd.DataFrame({"signal_date": sig[ok], "trade_date": cal[pos[ok]]})
    return df.drop_duplicates("trade_date", keep="last").reset_index(drop=True)


def build_monthly(rule: str, params: dict, noise_obs: pd.Series, calendar: pd.DatetimeIndex,
                  window_months: int = MONTHLY_WINDOW, sampling: str = "monthly") -> pd.DataFrame:
    """Daily frame on the calendar (from the first observation): the latest monthly signal known at
    each close (signal_date, noise_bp, z) and w_market, the weight held over the next day. Before
    the signal has a full window the strategy holds the market (w = 1), as in the weekly version."""
    sig = (weekly_signals(noise_obs, calendar, window_months) if sampling == "weekly"
           else monthly_signals(noise_obs, window_months))  # window_months = the window in samples
    target = target_from_z(rule, params, sig["z"])
    cal = pd.DatetimeIndex(calendar).sort_values()
    cal = cal[cal >= sig.index[0]]
    sched = monthly_schedule(sig.index, cal)
    w = pd.Series(np.nan, index=cal)
    w.loc[pd.DatetimeIndex(sched["trade_date"])] = target.reindex(sched["signal_date"]).fillna(1.0).to_numpy()
    w.iloc[0] = 1.0 if np.isnan(w.iloc[0]) else w.iloc[0]
    s = sig.rename_axis("signal_date").reset_index()
    known = pd.merge_asof(pd.DataFrame({"date": cal}), s.assign(date=s["signal_date"]),
                          on="date", direction="backward").set_index("date")
    return pd.DataFrame({"signal_date": known["signal_date"], "noise_bp": known["noise_bp"],
                         "z": known["z"], "w_market": w.ffill()})


def write_monthly(noise_obs: pd.Series, calendar: pd.DatetimeIndex, choice: dict, out_dir: Path,
                  window_months: int = MONTHLY_WINDOW) -> dict[str, pd.DataFrame]:
    """Monthly variant of the frozen z-based rules (k from `choice`, W replaced by window_months).
    Writes weights_<rule>_monthly.csv with columns date,signal_date,noise_bp,z,w_market."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cal = calendar[calendar <= noise_obs.index[-1] + pd.offsets.MonthEnd(0)]
    frames = {"buy_and_hold": build_monthly("buy_and_hold", {}, noise_obs, cal, window_months)}
    for rule in ("binary", "linear"):
        p = {k: v for k, v in choice["chosen"][rule]["params"].items() if k != "W"}
        frames[rule] = build_monthly(rule, p, noise_obs, cal, window_months)
    for name, df in frames.items():
        o = df.reset_index()
        o.columns = ["date", "signal_date", "noise_bp", "z", "w_market"]
        for c in ("date", "signal_date"):
            o[c] = o[c].dt.strftime("%Y-%m-%d")
        o.to_csv(out_dir / f"weights_{name}_monthly.csv", index=False, float_format="%.6f")
    print(f"wrote monthly weights ({window_months}-month window) for {list(frames)} to {out_dir}")
    return frames


# ---------------------------------------------------------------------------- performance


def portfolio_returns(w_market: pd.Series, rets: pd.DataFrame) -> pd.DataFrame:
    """Gross daily returns: weight on row d earns day d+1's return. Indexed by the return date."""
    w_prev = w_market.reindex(rets.index).ffill().shift(1)
    r = rets.assign(w=w_prev).dropna(subset=["w"])
    r["rp"] = r["w"] * r["rm"] + (1 - r["w"]) * r["rf"]
    r["ex"] = r["rp"] - r["rf"]
    return r


def metrics(r: pd.DataFrame) -> dict:
    ex = r["ex"]
    wealth = (1 + r["rp"]).cumprod()
    dd = wealth / wealth.cummax() - 1
    years = len(r) / ANN
    return {
        "n_days": int(len(r)),
        "ann_return": float(wealth.iloc[-1] ** (1 / years) - 1),
        "ann_vol": float(r["rp"].std() * np.sqrt(ANN)),
        "sharpe": float(ex.mean() / ex.std() * np.sqrt(ANN)),
        "max_dd": float(dd.min()),
        "pct_in_market": float(r["w"].mean()),
        "n_trades": int((r["w"].diff().abs() > 1e-12).sum()),
    }


def period(r: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    return r.loc[start:end]


# ---------------------------------------------------------------------------- training


def grid() -> list[tuple[str, dict]]:
    g = []
    for W in WINDOWS:
        g += [("binary", {"k": k, "W": W}) for k in K_GRID]
        g += [("linear", {"k1": a, "k2": b, "W": W}) for a, b in K12_GRID]
        g += [("change", {"W": W})]
    return g


def warmup_end(noise_aligned: pd.Series) -> pd.Timestamp:
    """First trade date on which every grid configuration has a defined signal, so all grid
    points (and buy_and_hold) are compared on the same days."""
    first = []
    for rule, p in grid():
        t, _ = target_weight(rule, p, noise_aligned)
        first.append(t.first_valid_index())
    sched = schedule(noise_aligned.index)
    later = sched[sched["signal_date"] >= max(first)]
    return later["trade_date"].iloc[0]


def train(noise_aligned: pd.Series, rets: pd.DataFrame) -> dict:
    eval_start = warmup_end(noise_aligned) + pd.Timedelta(days=1)  # first return earned on a signal weight
    start = max(eval_start, pd.Timestamp(TRAIN[0])).strftime("%Y-%m-%d")
    rows = []
    for rule, p in [("buy_and_hold", {})] + grid():
        w = build(rule, p, noise_aligned)["w_market"]
        m = metrics(period(portfolio_returns(w, rets), start, TRAIN[1]))
        rows.append({"rule": rule, "params": p, **m})
    best = {}
    for rule in RULES:
        cand = [r for r in rows if r["rule"] == rule]
        top = max(cand, key=lambda r: r["sharpe"])  # ties: first in grid order
        best[rule] = {"params": top["params"], "train_sharpe": top["sharpe"]}
    return {
        "objective": "annualized Sharpe of daily excess returns (portfolio - rf), gross (0 cost)",
        "train_period": [start, TRAIN[1]],
        "train_note": "evaluation starts after the longest warm-up in the grid so all configs share the same days",
        "noise_file": rel(NOISE_CSV),
        "schedule": "signal at Wednesday close (last trading day <= Wednesday), trade at next trading day's close",
        "chosen": best,
        "grid": rows,
    }


# ---------------------------------------------------------------------------- outputs


def write_weights(noise_aligned: pd.Series, choice: dict, out_dir: Path) -> dict[str, pd.DataFrame]:
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = {"buy_and_hold": build("buy_and_hold", {"W": WINDOWS[0]}, noise_aligned)}
    for rule in RULES:
        frames[rule] = build(rule, choice["chosen"][rule]["params"], noise_aligned)
    for name, df in frames.items():
        o = df.reset_index().rename(columns={"index": "date"})
        o.columns = ["date", "noise_bp", "z", "w_market"]
        o["date"] = o["date"].dt.strftime("%Y-%m-%d")
        o.to_csv(out_dir / f"weights_{name}.csv", index=False, float_format="%.6f")
    return frames


def preview(frames: dict[str, pd.DataFrame], rets: pd.DataFrame, train_start: str) -> pd.DataFrame:
    rows = []
    for label, (a, b) in {"train": (train_start, TRAIN[1]), "test": TEST}.items():
        for name, df in frames.items():
            m = metrics(period(portfolio_returns(df["w_market"], rets), a, b))
            rows.append({"period": f"{label} {a[:4]}-{b[:4]}", "rule": name, **m})
    return pd.DataFrame(rows)


def plot(frames: dict[str, pd.DataFrame], rets: pd.DataFrame, start: str, choice: dict, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colors = {"buy_and_hold": "#4a4a4a", "binary": "#1f6fb4", "linear": "#d9822b", "change": "#2a9d5c"}
    fig, ax = plt.subplots(figsize=(11, 5.5))
    end = frames["buy_and_hold"].index[-1]
    for name, df in frames.items():
        r = portfolio_returns(df["w_market"], rets).loc[start:end]
        wealth = (1 + r["rp"]).cumprod()
        if name == "buy_and_hold":
            lab = "buy and hold (market)"
        else:
            p = choice["chosen"][name]["params"]
            lab = f"{name} ({', '.join(f'{k}={v}' for k, v in p.items())})"
        ax.plot(wealth.index, wealth, color=colors[name], lw=1.6 if name == "buy_and_hold" else 1.2, label=lab)
    ax.axvspan(pd.Timestamp(TEST[0]), end, color="#999999", alpha=0.12, lw=0)
    ax.text(pd.Timestamp(TEST[0]) + pd.Timedelta(days=60), 0.97, "test 2006-2025", transform=ax.get_xaxis_transform(),
            va="top", fontsize=9, color="#555555")
    ax.text(pd.Timestamp(start) + pd.Timedelta(days=60), 0.97, "train (parameters chosen here)",
            transform=ax.get_xaxis_transform(), va="top", fontsize=9, color="#555555")
    ax.set_yscale("log")
    ax.set_ylabel("growth of $1 (log scale, gross, 0 cost)")
    ax.set_title("Noise-timing rules vs buy and hold, weekly rebalance")
    ax.grid(True, which="both", alpha=0.25)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(frameon=False, loc="lower right", fontsize=9)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def fmt_preview(df: pd.DataFrame) -> str:
    lines = ["| Period | Rule | Ann. return | Vol | Sharpe | Max DD | % in market | Trades |",
             "|---|---|---|---|---|---|---|---|"]
    for _, r in df.iterrows():
        lines.append(f"| {r.period} | {r.rule} | {r.ann_return:.2%} | {r.ann_vol:.2%} | {r.sharpe:.2f} | "
                     f"{r.max_dd:.1%} | {r.pct_in_market:.1%} | {r.n_trades} |")
    return "\n".join(lines)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--noise", type=Path, default=NOISE_CSV, help="noise CSV with columns date,noise_bp")
    ap.add_argument("--returns", type=Path, default=RETURNS_CSV)
    ap.add_argument("--out", type=Path, default=OUT_DIR, help="directory for weights_<rule>.csv")
    ap.add_argument("--choice", type=Path, default=OUT_DIR / "train_choice.json")
    ap.add_argument("--retrain", action="store_true", help="recompute the 1987-2005 grid and overwrite --choice")
    ap.add_argument("--preview", action="store_true", help="print the train/test preview table and save the figure")
    ap.add_argument("--schedule", choices=("weekly", "monthly"), default="weekly",
                    help="monthly: frozen k, z on month-end samples over --window-months; writes "
                         "weights_<rule>_monthly.csv (no training, no preview)")
    ap.add_argument("--window-months", type=int, default=MONTHLY_WINDOW)
    args = ap.parse_args(argv)

    rets = load_returns(args.returns)
    if args.schedule == "monthly":
        write_monthly(load_noise(args.noise), rets.index, json.loads(args.choice.read_text()), args.out,
                      args.window_months)
        return
    noise =align_noise(load_noise(args.noise), rets.index)

    if args.retrain or not args.choice.exists():
        choice = train(noise, rets)
        choice["noise_file"] = rel(args.noise)
        args.choice.write_text(json.dumps(choice, indent=2))
        print(f"trained on {choice['train_period']} -> {args.choice}")
    else:
        choice = json.loads(args.choice.read_text())
        print(f"using frozen choice from {args.choice}")
    for rule, c in choice["chosen"].items():
        print(f"  {rule:7s} {c['params']}  train Sharpe {c['train_sharpe']:.3f}")

    frames = write_weights(noise, choice, args.out)
    print(f"wrote weights for {list(frames)} to {args.out} ({noise.index[0].date()} to {noise.index[-1].date()})")

    if args.preview:
        pv = preview(frames, rets, choice["train_period"][0])
        print(fmt_preview(pv))
        plot(frames, rets, choice["train_period"][0], choice, FIG)
        print(f"figure -> {FIG}")


if __name__ == "__main__":
    main()
