"""T9 · Evaluation of the frozen noise-timing rules against buy and hold.

Reads the frozen weights written by T8 (`final/backtest/weights_<rule>.csv`, `w_market` on row d is
held over day d+1), the daily returns (`final/data/processed/returns.csv`) and the frozen choice
(`final/backtest/train_choice.json`). Nothing here re-chooses parameters.

Outputs
- `final/backtest/results.json`  metrics per period x strategy x cost level, significance tests,
  break-even costs and robustness checks.
- `final/reports/t9_evaluation.md` the written evaluation.
- `final/figures/t9_*.png`         equity curves, drawdowns, net Sharpe vs cost, robustness grid.

Return accounting (per day d, indexed by the return date):
    r_p(d) = w(d-1) * rm(d) + (1 - w(d-1)) * rf(d) - c * |w(d) - w(d-1)|
The weight chosen at the close of d earns day d+1; the cost of moving to it is paid at the close of
d, i.e. it is charged in day d's return (the day the trade happens).

The Jobson-Korkie test with Memmel's (2003) correction is reimplemented here: the file
`assignment_4/sharpe_difference_test.py` named in the task brief does not exist in the repo.
Formula: Memmel, C. (2003), "Performance hypothesis testing with the Sharpe ratio", Finance Letters
1, 21-23, correcting Jobson & Korkie (1981), J. Finance 36(4).

Monthly variant: `weights_{binary,linear}_monthly.csv`, written by
`uv run python final/backtest/strategy.py --schedule monthly --out final/backtest` (T11's build_monthly,
authors' series, frozen k, nothing re-tuned), is evaluated alongside the weekly rules.

Run from the repo root:  uv run python final/backtest/evaluate.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import optimize, stats

ROOT = Path(__file__).resolve().parents[2]
BT = ROOT / "final/backtest"
sys.path.insert(0, str(BT))
import strategy as S  # noqa: E402  (T8 code, reused for the robustness grid)

RETURNS_CSV = ROOT / "final/data/processed/returns.csv"
CHOICE_JSON = BT / "train_choice.json"
RESULTS_JSON = BT / "results.json"
REPORT_MD = ROOT / "final/reports/t9_evaluation.md"
FIG_DIR = ROOT / "final/figures"

ANN = 252
WEEKLY = ("binary", "linear", "change")
# monthly variant (T11's strategy.build_monthly): month-end signal, z over 36 monthly samples, frozen k,
# trade at the next trading day's close. build_monthly supports the z-based rules only, so there is no
# monthly `change` rule.
MONTHLY = ("binary_monthly", "linear_monthly")
RULES = WEEKLY + MONTHLY
STRATS = ("buy_and_hold",) + RULES


def base(s: str) -> str:
    return s.removesuffix("_monthly")


def is_monthly(s: str) -> bool:
    return s.endswith("_monthly")
COSTS_BP = (0, 1, 5, 10, 20)
END = "2025-12-31"
TEST = ("2006-01-01", END)
BOOT_REPS = 5000
BOOT_BLOCK = 20
SEED = 20261202

# crisis spells examined for exit / re-entry timing (wider than the exclusion windows)
TIMING_WINDOWS = {"gfc_2008": ("2008-06-01", "2009-06-30"), "covid_2020": ("2020-01-15", "2020-06-30")}
MARKET_BOTTOMS = {"gfc_2008": "2009-03-09", "covid_2020": "2020-03-23"}

CRISES = {
    "oct_1987": ("1987-10-01", "1987-10-31"),
    "ltcm_1998": ("1998-08-01", "1998-10-31"),
    "gfc_2008": ("2008-09-01", "2009-02-28"),
    "covid_2020": ("2020-03-01", "2020-04-30"),
}

# 5-year blocks aligned with the train/test split
BLOCKS = [
    ("1990-02-02", "1995-12-31"),
    ("1996-01-01", "2000-12-31"),
    ("2001-01-01", "2005-12-31"),
    ("2006-01-01", "2010-12-31"),
    ("2011-01-01", "2015-12-31"),
    ("2016-01-01", "2020-12-31"),
    ("2021-01-01", "2025-12-31"),
]

# palette: reference categorical order (dataviz skill), fixed per strategy
COLORS = {"buy_and_hold": "#257de0", "binary": "#f47230", "linear": "#00b894", "change": "#f2a600"}
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"


# ------------------------------------------------------------------------------- data


def load_returns(path: Path = RETURNS_CSV) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["date"]).set_index("date").sort_index()
    return df.loc[:END, ["rm", "rf"]]


def load_weights(rule: str) -> pd.Series:
    df = pd.read_csv(BT / f"weights_{rule}.csv", parse_dates=["date"]).set_index("date")
    return df["w_market"].astype(float).loc[:END]


def load_choice() -> dict:
    return json.loads(CHOICE_JSON.read_text())


def periods(choice: dict) -> dict[str, tuple[str, str]]:
    start = choice["train_period"][0]
    return {"train": (start, choice["train_period"][1]), "test": TEST, "full": (start, END)}


# ------------------------------------------------------------------------- accounting


def portfolio_returns(w: pd.Series, rets: pd.DataFrame, cost_bp: float = 0.0) -> pd.DataFrame:
    """Daily net returns indexed by return date. `w` row d is the weight held over day d+1.

    Cost c * |w(d) - w(d-1)| is charged in day d's return (the trade is at d's close)."""
    w = w.reindex(rets.index).ffill()
    held = w.shift(1)
    trade = w.diff().abs().fillna(0.0)
    r = rets.assign(w=held, trade=trade).dropna(subset=["w"])
    c = cost_bp / 1e4
    r["cost"] = c * r["trade"]
    r["rp"] = r["w"] * r["rm"] + (1 - r["w"]) * r["rf"] - r["cost"]
    r["ex"] = r["rp"] - r["rf"]
    r["mex"] = r["rm"] - r["rf"]
    return r


def sharpe(ex: np.ndarray | pd.Series) -> float:
    ex = np.asarray(ex, dtype=float)
    sd = ex.std(ddof=1)
    return float(ex.mean() / sd * np.sqrt(ANN)) if sd > 0 else float("nan")


def sortino(ex: np.ndarray | pd.Series) -> float:
    ex = np.asarray(ex, dtype=float)
    dd = np.sqrt(np.mean(np.minimum(ex, 0.0) ** 2))
    return float(ex.mean() / dd * np.sqrt(ANN)) if dd > 0 else float("nan")


def drawdown(rp: pd.Series) -> pd.Series:
    wealth = (1 + rp).cumprod()
    peak = np.maximum(wealth.cummax(), 1.0)  # start from wealth 1 so a first-day loss counts
    return wealth / peak - 1


def max_drawdown(rp: pd.Series) -> float:
    return float(drawdown(rp).min())


def nw_lags(n: int) -> int:
    return int(np.floor(4 * (n / 100) ** (2 / 9)))


def ols_nw(y: np.ndarray, x: np.ndarray, lags: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """OLS of y on [1, x] with Newey-West (Bartlett) standard errors."""
    X = np.column_stack([np.ones_like(x), x])
    n = len(y)
    lags = nw_lags(n) if lags is None else lags
    XtX_inv = np.linalg.pinv(X.T @ X)  # pinv: a constant regressor (toy tests) is singular
    b = XtX_inv @ X.T @ y
    u = y - X @ b
    Xu = X * u[:, None]
    S_ = Xu.T @ Xu
    for L in range(1, lags + 1):
        g = Xu[L:].T @ Xu[:-L]
        S_ += (1 - L / (lags + 1)) * (g + g.T)
    V = XtX_inv @ S_ @ XtX_inv
    return b, np.sqrt(np.clip(np.diag(V), 0.0, None))


def metrics(r: pd.DataFrame) -> dict:
    years = len(r) / ANN
    wealth = float((1 + r["rp"]).prod())
    cagr = wealth ** (1 / years) - 1
    mdd = max_drawdown(r["rp"])
    b, se = ols_nw(r["ex"].to_numpy(), r["mex"].to_numpy())
    resid_sd = float(np.std(r["ex"].to_numpy() - b[0] - b[1] * r["mex"].to_numpy()))
    # buy and hold regressed on itself has zero residuals: its alpha t is undefined, not a number
    alpha_t = b[0] / se[0] if resid_sd > 1e-10 else float("nan")
    return {
        "start": r.index[0].strftime("%Y-%m-%d"),
        "end": r.index[-1].strftime("%Y-%m-%d"),
        "n_days": int(len(r)),
        "ann_return": float(cagr),
        "ann_vol": float(r["rp"].std(ddof=1) * np.sqrt(ANN)),
        "sharpe": sharpe(r["ex"]),
        "sortino": sortino(r["ex"]),
        "max_dd": mdd,
        "calmar": float(cagr / abs(mdd)) if mdd < 0 else float("nan"),
        "alpha_ann": float(b[0] * ANN),
        "alpha_t_nw": float(alpha_t),
        "beta": float(b[1]),
        "pct_in_market": float(r["w"].mean()),
        "pct_days_fully_in": float((r["w"] >= 1 - 1e-12).mean()),
        "n_switches": int((r["trade"] > 1e-12).sum()),
        "turnover_ann": float(r["trade"].sum() / years),
        "total_cost": float(r["cost"].sum()),
    }


# ------------------------------------------------------------------------ significance


def jk_memmel(ex1: np.ndarray, ex2: np.ndarray) -> dict:
    """Jobson-Korkie test of SR1 = SR2 with Memmel's correction (daily, iid normal returns).

    z = (SR1 - SR2) / sqrt(V),  V = [2 - 2 rho + 0.5 (SR1^2 + SR2^2 - 2 SR1 SR2 rho^2)] / T
    with SR the per-period (daily) Sharpe ratios and rho the correlation of the two return series."""
    ex1, ex2 = np.asarray(ex1, float), np.asarray(ex2, float)
    T = len(ex1)
    s1 = ex1.mean() / ex1.std(ddof=1)
    s2 = ex2.mean() / ex2.std(ddof=1)
    rho = float(np.corrcoef(ex1, ex2)[0, 1]) if not np.allclose(ex1, ex2) else 1.0
    V = (2 - 2 * rho + 0.5 * (s1**2 + s2**2 - 2 * s1 * s2 * rho**2)) / T
    d = s1 - s2
    if V <= 1e-18:
        z, p = 0.0, 1.0
    else:
        z = d / np.sqrt(V)
        p = 2 * stats.norm.sf(abs(z))
    return {"sr_diff_ann": float(d * np.sqrt(ANN)), "rho": rho, "z": float(z), "p_two_sided": float(p),
            "p_one_sided": float(stats.norm.sf(z)) if V > 1e-18 else 0.5, "T": T}


def stationary_indices(T: int, reps: int, block: float, rng: np.random.Generator) -> np.ndarray:
    """Politis-Romano stationary bootstrap indices, shape (reps, T), mean block length `block`."""
    p = 1.0 / block
    idx = np.empty((reps, T), dtype=np.int64)
    idx[:, 0] = rng.integers(0, T, reps)
    new = rng.random((reps, T)) < p
    starts = rng.integers(0, T, (reps, T))
    for t in range(1, T):
        idx[:, t] = np.where(new[:, t], starts[:, t], (idx[:, t - 1] + 1) % T)
    return idx


def _sharpe_rows(x: np.ndarray) -> np.ndarray:
    sd = x.std(axis=1, ddof=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return x.mean(axis=1) / sd * np.sqrt(ANN)


def bootstrap_sharpe_diff(ex1: np.ndarray, ex2: np.ndarray, idx: np.ndarray) -> dict:
    """Paired stationary bootstrap of SR1 - SR2 (annualized). Percentile 95% CI; two-sided p from
    the bootstrap distribution recentred at zero (share of |d* - d| >= |d|)."""
    ex1, ex2 = np.asarray(ex1, float), np.asarray(ex2, float)
    d = sharpe(ex1) - sharpe(ex2)
    db = np.nan_to_num(_sharpe_rows(ex1[idx]) - _sharpe_rows(ex2[idx]), nan=0.0)
    lo, hi = np.percentile(db, [2.5, 97.5])
    p = float(np.mean(np.abs(db - d) >= abs(d))) if abs(d) > 0 else 1.0
    return {"sr_diff_ann": float(d), "ci95": [float(lo), float(hi)], "p_two_sided": p,
            "share_diff_le_0": float(np.mean(db <= 0)), "boot_sd": float(db.std(ddof=1)),
            "reps": int(idx.shape[0]), "mean_block": BOOT_BLOCK}


# ---------------------------------------------------------------------------------- costs


def break_even_cost(w: pd.Series, rets: pd.DataFrame, bh_sharpe: float, start: str, end: str,
                    hi_bp: float = 5000.0) -> float | None:
    """Cost (bp per unit |dw|) at which the rule's Sharpe over [start, end] equals bh_sharpe.
    None if the rule's gross Sharpe is already below buy and hold."""
    def f(c):
        return sharpe(portfolio_returns(w, rets, c).loc[start:end, "ex"]) - bh_sharpe
    if f(0.0) <= 0:
        return None
    if f(hi_bp) > 0:
        return float("inf")
    return float(optimize.brentq(f, 0.0, hi_bp, xtol=1e-6))


# ---------------------------------------------------------------------------- robustness


def force_market(w: pd.Series, start: str, end: str) -> pd.Series:
    """Hold the market (w = 1) over every return day in [start, end]: set w = 1 on each row whose
    next trading day lies in the window (row d's weight earns day d+1)."""
    w = w.copy()
    nxt = pd.Series(w.index[1:].append(pd.DatetimeIndex([w.index[-1] + pd.Timedelta(days=1)])),
                    index=w.index)
    mask = (nxt >= pd.Timestamp(start)) & (nxt <= pd.Timestamp(end))
    w[mask] = 1.0
    return w


def grid_test(choice: dict, rets: pd.DataFrame, pers: dict) -> list[dict]:
    noise = S.align_noise(S.load_noise(), S.load_returns().index)
    out = []
    for g in choice["grid"]:
        if g["rule"] == "buy_and_hold":
            continue
        w = S.build(g["rule"], g["params"], noise)["w_market"].loc[:END]
        r = portfolio_returns(w, rets)
        row = {"rule": g["rule"], "params": g["params"], "train_sharpe_t8": g["sharpe"]}
        wx = force_market(force_market(w, *CRISES["gfc_2008"]), *CRISES["covid_2020"])
        row["test_sharpe_ex_crises"] = sharpe(portfolio_returns(wx, rets).loc[TEST[0]:TEST[1], "ex"])
        for name, (a, b) in pers.items():
            row[f"{name}_sharpe"] = sharpe(r.loc[a:b, "ex"])
            row[f"{name}_sharpe_5bp"] = sharpe(portfolio_returns(w, rets, 5).loc[a:b, "ex"])
        out.append(row)
    return out


def market_drawdown(rets: pd.DataFrame) -> pd.Series:
    """Market drawdown from its running peak at each close (wealth from rm, since the data start)."""
    return drawdown(rets["rm"])


def out_spells(w: pd.Series, start: str, end: str) -> list[tuple[pd.Timestamp, pd.Timestamp | None, float]]:
    """Spells with w < 1 that overlap [start, end]: (exit trade date, re-entry trade date, min w).

    Dates are trade dates: the weight changes at that close (row d's w is held over d+1)."""
    w = w.loc[:END]
    out = (w < 1 - 1e-12).astype(int)
    chg = out.diff().fillna(0)
    exits = list(w.index[chg > 0])
    entries = list(w.index[chg < 0])
    spells = []
    for x in exits:
        nxt = [e for e in entries if e > x]
        e = nxt[0] if nxt else None
        if x <= pd.Timestamp(end) and (e is None or e >= pd.Timestamp(start)):
            spells.append((x, e, float(w.loc[x:e].iloc[:-1].min() if e is not None else w.loc[x:].min())))
    return spells


def crisis_timing(W: dict, rets: pd.DataFrame) -> dict:
    mdd = market_drawdown(rets)
    wealth = (1 + rets["rm"]).cumprod()
    out = {}
    for crisis, (lo, hi) in TIMING_WINDOWS.items():
        bottom = pd.Timestamp(MARKET_BOTTOMS[crisis])
        out[crisis] = {"window": [lo, hi], "market_bottom": MARKET_BOTTOMS[crisis],
                       "market_dd_at_bottom": float(mdd.loc[bottom]), "spells": {}}
        for s in RULES:
            rows = []
            for x, e, wmin in out_spells(W[s], lo, hi):
                row = {"exit": x.strftime("%Y-%m-%d"), "market_dd_at_exit": float(mdd.loc[x]),
                       "exit_after_bottom": bool(x > bottom), "min_w": wmin,
                       "reentry": e.strftime("%Y-%m-%d") if e is not None else None}
                if e is not None:
                    row["market_dd_at_reentry"] = float(mdd.loc[e])
                    row["reentry_after_bottom"] = bool(e > bottom)
                    # market return earned (or avoided) while out: closes x -> e
                    row["market_return_while_out"] = float(wealth.loc[e] / wealth.loc[x] - 1)
                    row["rf_return_while_out"] = float((1 + rets["rf"].loc[x:e].iloc[1:]).prod() - 1)
                    row["trading_days_out"] = int(len(rets.loc[x:e]) - 1)
                rows.append(row)
            out[crisis]["spells"][s] = rows
    return out


# --------------------------------------------------------------------------------- figures


def _style(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(INK2)
    ax.tick_params(colors=INK2, labelsize=9)
    ax.grid(True, color=GRID, lw=0.8)
    ax.set_axisbelow(True)


def label_of(rule: str, choice: dict) -> str:
    if rule == "buy_and_hold":
        return "buy and hold"
    p = choice["chosen"][base(rule)]["params"]
    if is_monthly(rule):
        p = {k: v for k, v in p.items() if k != "W"}
        return f"{base(rule)} monthly (" + ", ".join(f"{k}={v:g}" for k, v in p.items()) + ", 36 mo)"
    return f"{rule} weekly (" + ", ".join(f"{k}={v:g}" for k, v in p.items()) + ")"


def color(s: str) -> str:
    return COLORS[base(s)]


def lstyle(s: str) -> str:
    return "--" if is_monthly(s) else "-"


def make_figures(W: dict, rets: pd.DataFrame, choice: dict, res: dict, grid: list[dict]) -> dict:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    FIG_DIR.mkdir(parents=True, exist_ok=True)
    a, b = TEST
    paths = {}

    # equity curves (log), gross; weekly solid, monthly dashed (5 bp curves are visually identical)
    fig, ax = plt.subplots(figsize=(10, 5.2))
    for s in STRATS:
        r = portfolio_returns(W[s], rets).loc[a:b]
        eq = (1 + r["rp"]).cumprod()
        ax.plot(eq.index, eq, color=color(s), lw=2 if not is_monthly(s) else 1.4, ls=lstyle(s),
                label=label_of(s, choice))
    ax.set_yscale("log")
    for lo, hi in (CRISES["gfc_2008"], CRISES["covid_2020"]):
        ax.axvspan(pd.Timestamp(lo), pd.Timestamp(hi), color="#efefef", zorder=0)
    _style(ax)
    ax.set_ylabel("Growth of $1 (log scale)", color=INK2)
    ax.set_title("Test period 2006-2025: growth of $1, gross (shaded: Sep 2008-Feb 2009, Mar-Apr 2020)",
                 color=INK, fontsize=11, loc="left")
    ax.legend(frameon=False, fontsize=8, ncol=2, loc="upper left")
    fig.tight_layout()
    paths["equity"] = FIG_DIR / "t9_equity_test.png"
    fig.savefig(paths["equity"], dpi=150)
    plt.close(fig)

    # drawdowns, small multiples (one per rule, buy and hold as reference in each)
    fig, axes = plt.subplots(3, 1, figsize=(10, 7), sharex=True, sharey=True)
    bh_dd = drawdown(portfolio_returns(W["buy_and_hold"], rets).loc[a:b, "rp"])
    for ax, s in zip(axes, WEEKLY):
        ax.fill_between(bh_dd.index, bh_dd * 100, 0, color=COLORS["buy_and_hold"], alpha=0.18, lw=0,
                        label="buy and hold")
        for v in (s, s + "_monthly"):
            if v not in W:
                continue
            dd = drawdown(portfolio_returns(W[v], rets).loc[a:b, "rp"])
            ax.plot(dd.index, dd * 100, color=color(v), lw=1.5 if v == s else 1.1, ls=lstyle(v),
                    label=label_of(v, choice) + ", gross")
        _style(ax)
        ax.set_ylabel("Drawdown (%)", color=INK2, fontsize=9)
        ax.legend(frameon=False, fontsize=8, loc="lower right")
    axes[0].set_title("Test period drawdowns from running peak", color=INK, fontsize=11, loc="left")
    fig.tight_layout()
    paths["drawdowns"] = FIG_DIR / "t9_drawdowns_test.png"
    fig.savefig(paths["drawdowns"], dpi=150)
    plt.close(fig)

    # net Sharpe vs cost (test)
    fig, ax = plt.subplots(figsize=(10.5, 4.6))
    bh = res["metrics"]["test"]["buy_and_hold"]["0"]["sharpe"]
    ax.axhline(bh, color=COLORS["buy_and_hold"], lw=2, label=f"buy and hold ({bh:.2f})")
    for s in RULES:
        ys = [res["metrics"]["test"][s][str(c)]["sharpe"] for c in COSTS_BP]
        ax.plot(COSTS_BP, ys, color=color(s), lw=2, ls=lstyle(s), marker="o" if not is_monthly(s) else "s",
                ms=6, label=label_of(s, choice))
    ax.axvspan(1, 5, color="#efefef", zorder=0)
    ax.text(3, ax.get_ylim()[1] - 0.01, "realistic ETF\nswitch cost", ha="center", va="top",
            fontsize=8, color=INK2)
    _style(ax)
    ax.set_xticks(COSTS_BP)
    ax.set_xlabel("Cost per unit of weight traded (bp)", color=INK2)
    ax.set_ylabel("Test Sharpe (2006-2025)", color=INK2)
    ax.set_title("Net Sharpe vs transaction cost, test period", color=INK, fontsize=11, loc="left")
    ax.legend(frameon=False, fontsize=8, loc="center left", bbox_to_anchor=(1.0, 0.5))
    fig.tight_layout()
    paths["cost"] = FIG_DIR / "t9_sharpe_vs_cost.png"
    fig.savefig(paths["cost"], dpi=150)
    plt.close(fig)

    # robustness grid: heatmap of Sharpe minus buy and hold, train vs test, all 21 settings
    from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm
    cmap = LinearSegmentedColormap.from_list("div", ["#ec4647", "#efefef", "#257de0"])
    bh_tr = res["metrics"]["train"]["buy_and_hold"]["0"]["sharpe"]
    labels, M = [], []
    for g in grid:
        p = g["params"]
        lab = g["rule"] + " " + ", ".join(f"{k}={v:g}" for k, v in p.items())
        if p == choice["chosen"][g["rule"]]["params"]:
            lab += "  (chosen)"
        labels.append(lab)
        M.append([g["train_sharpe"] - bh_tr, g["test_sharpe"] - bh])
    M = np.array(M)
    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(11, 7.5), gridspec_kw={"width_ratios": [1, 1.3]})
    lim = np.nanmax(np.abs(M))
    ax.imshow(M, cmap=cmap, norm=TwoSlopeNorm(0, -lim, lim), aspect="auto")
    for i in range(M.shape[0]):
        for j in range(2):
            ax.text(j, i, f"{M[i, j]:+.2f}", ha="center", va="center", fontsize=8, color=INK)
    ax.set_xticks([0, 1], ["train\n1990-2005", "test\n2006-2025"])
    ax.set_yticks(range(len(labels)), labels, fontsize=8)
    ax.tick_params(colors=INK2, length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_title("Sharpe minus buy and hold (gross)", color=INK, fontsize=10, loc="left")
    for g in grid:
        s = g["rule"]
        chosen = g["params"] == choice["chosen"][s]["params"]
        ax2.scatter(g["train_sharpe"], g["test_sharpe"], s=90 if chosen else 40, color=COLORS[s],
                    edgecolor=INK if chosen else "white", lw=1.5, zorder=3)
    for s in WEEKLY:
        ax2.scatter([], [], color=COLORS[s], s=40, label=s)
    ax2.scatter([], [], color="white", edgecolor=INK, s=90, label="chosen (ringed)")
    ax2.axvline(bh_tr, color=COLORS["buy_and_hold"], lw=1.5, ls="--")
    ax2.axhline(bh, color=COLORS["buy_and_hold"], lw=1.5, ls="--", label="buy and hold")
    _style(ax2)
    ax2.set_xlabel("Train Sharpe (1990-2005)", color=INK2)
    ax2.set_ylabel("Test Sharpe (2006-2025)", color=INK2)
    rho = stats.spearmanr([g["train_sharpe"] for g in grid], [g["test_sharpe"] for g in grid])[0]
    ax2.set_title(f"All 21 weekly settings: train vs test (Spearman {rho:+.2f})", color=INK, fontsize=10,
                  loc="left")
    ax2.legend(frameon=False, fontsize=8, loc="lower right")
    fig.tight_layout()
    paths["grid"] = FIG_DIR / "t9_robustness_grid.png"
    fig.savefig(paths["grid"], dpi=150)
    plt.close(fig)
    return paths


# ----------------------------------------------------------------------------------- main


def evaluate() -> dict:
    rets = load_returns()
    choice = load_choice()
    pers = periods(choice)
    W = {s: load_weights(s) for s in STRATS}

    # 1 + 3: metrics per period x strategy x cost
    met: dict = {}
    for pname, (a, b) in pers.items():
        met[pname] = {}
        for s in STRATS:
            met[pname][s] = {str(c): metrics(portfolio_returns(W[s], rets, c).loc[a:b]) for c in COSTS_BP}

    # 3: break-even cost per period
    be = {}
    for pname, (a, b) in pers.items():
        bh = met[pname]["buy_and_hold"]["0"]["sharpe"]
        be[pname] = {s: break_even_cost(W[s], rets, bh, a, b) for s in RULES}

    # 2: significance on the test period (gross and 5 bp)
    a, b = TEST
    bh_ex = portfolio_returns(W["buy_and_hold"], rets).loc[a:b, "ex"].to_numpy()
    rng = np.random.default_rng(SEED)
    idx = stationary_indices(len(bh_ex), BOOT_REPS, BOOT_BLOCK, rng)
    sig = {}
    for s in RULES:
        sig[s] = {}
        for c in (0, 5):
            r = portfolio_returns(W[s], rets, c).loc[a:b]
            ex = r["ex"].to_numpy()
            sig[s][str(c)] = {
                "jobson_korkie_memmel": jk_memmel(ex, bh_ex),
                "stationary_bootstrap": bootstrap_sharpe_diff(ex, bh_ex, idx),
                "alpha_ann": met["test"][s][str(c)]["alpha_ann"],
                "alpha_t_nw": met["test"][s][str(c)]["alpha_t_nw"],
                "nw_lags": nw_lags(len(ex)),
            }
    sig["buy_and_hold_vs_itself"] = {
        "jobson_korkie_memmel": jk_memmel(bh_ex, bh_ex),
        "stationary_bootstrap": bootstrap_sharpe_diff(bh_ex, bh_ex, idx[:200]),
    }

    # 4a: crisis exclusion (w forced to 1), one at a time and the two test crises together
    excl = {}
    scen = {k: [v] for k, v in CRISES.items()}
    scen["gfc_2008+covid_2020"] = [CRISES["gfc_2008"], CRISES["covid_2020"]]
    for name, wins in scen.items():
        excl[name] = {"windows": wins}
        for pname, (pa, pb) in pers.items():
            if not any(pd.Timestamp(lo) <= pd.Timestamp(pb) and pd.Timestamp(hi) >= pd.Timestamp(pa)
                       for lo, hi in wins):
                continue
            row = {}
            for s in STRATS:
                w = W[s]
                for lo, hi in wins:
                    w = force_market(w, lo, hi)
                row[s] = {}
                for c in (0, 5):
                    m = metrics(portfolio_returns(w, rets, c).loc[pa:pb])
                    row[s][str(c)] = {k: m[k] for k in ("sharpe", "ann_return", "max_dd", "alpha_ann",
                                                        "alpha_t_nw")}
                    if s != "buy_and_hold" and pname == "test" and c == 0:
                        bhx = portfolio_returns(W["buy_and_hold"], rets).loc[pa:pb, "ex"].to_numpy()
                        ex = portfolio_returns(w, rets).loc[pa:pb, "ex"].to_numpy()
                        row[s]["0"]["jk_p"] = jk_memmel(ex, bhx)["p_two_sided"]
            excl[name][pname] = row
    excl["note"] = ("oct_1987 falls before the scored sample (1990-02-02 on) and inside every rule's "
                    "warm-up (w = 1), so it changes nothing and is listed for completeness only.")
    oct87 = {s: float(W[s].loc["1987-09-30":"1987-10-30"].min()) for s in STRATS}
    excl["oct_1987_min_weight"] = oct87

    # crisis timing: out-of-market spells around 2008-09 and 2020
    timing = crisis_timing(W, rets)

    # 4b: grid
    grid = grid_test(choice, rets, pers)
    tr = [g["train_sharpe"] for g in grid]
    te = [g["test_sharpe"] for g in grid]
    bh_te = met["test"]["buy_and_hold"]["0"]["sharpe"]
    bh_tr = met["train"]["buy_and_hold"]["0"]["sharpe"]
    grid_summary = {
        "spearman_train_test": float(stats.spearmanr(tr, te)[0]),
        "n_beat_bh_train": int(sum(x > bh_tr for x in tr)),
        "n_beat_bh_test": int(sum(x > bh_te for x in te)),
        "n_beat_bh_test_5bp": int(sum(g["test_sharpe_5bp"] > bh_te for g in grid)),
        "n_beat_bh_test_ex_crises": int(sum(g["test_sharpe_ex_crises"] > bh_te for g in grid)),
        "test_sharpe_ex_crises_median": float(np.median([g["test_sharpe_ex_crises"] for g in grid])),
        "chosen_test_rank": {s: 1 + sum(g["test_sharpe"] > next(x["test_sharpe"] for x in grid
                                         if x["rule"] == s and x["params"] == choice["chosen"][s]["params"])
                                         for g in grid) for s in WEEKLY},
        "test_sharpe_min": float(min(te)), "test_sharpe_median": float(np.median(te)),
        "test_sharpe_max": float(max(te)),
    }

    # 4c: 5-year blocks
    blocks = []
    for lo, hi in BLOCKS:
        row = {"start": lo, "end": hi}
        for s in STRATS:
            r = portfolio_returns(W[s], rets).loc[lo:hi]
            row[s] = sharpe(r["ex"])
            row[s + "_5bp"] = sharpe(portfolio_returns(W[s], rets, 5).loc[lo:hi, "ex"])
            row[s + "_switches"] = int((r["trade"] > 1e-12).sum())
        blocks.append(row)

    res = {
        "generated_by": "final/backtest/evaluate.py",
        "inputs": {"returns": "final/data/processed/returns.csv",
                   "weights": {s: f"final/backtest/weights_{s}.csv" for s in STRATS},
                   "choice": "final/backtest/train_choice.json"},
        "chosen_params": {s: ({k: v for k, v in choice["chosen"][base(s)]["params"].items() if k != "W"}
                              | {"window_months": S.MONTHLY_WINDOW} if is_monthly(s)
                              else choice["chosen"][s]["params"]) for s in RULES},
        "monthly_note": ("monthly variant from strategy.build_monthly (T11): signal at each month's last noise "
                         "observation, z over the trailing 36 monthly samples (sample sd, full window), frozen k "
                         "(linear: frozen k1, k2; its weekly W = 252 is replaced by 36 months), trade at the next "
                         "trading day's close. No monthly `change` rule: build_monthly supports z-based rules only."),
        "crisis_timing": timing,
        "periods": pers,
        "accounting": ("r_p(d) = w(d-1) rm(d) + (1-w(d-1)) rf(d) - c |w(d)-w(d-1)|; w(d) is held over d+1, "
                       "cost charged on the trade day; Sharpe/Sortino use daily excess returns x sqrt(252); "
                       "ann_return is CAGR; alpha/beta from OLS of excess on market excess, alpha x 252, "
                       "Newey-West t with floor(4 (T/100)^(2/9)) lags"),
        "costs_bp": list(COSTS_BP),
        "metrics": met,
        "break_even_cost_bp": be,
        "significance_test": sig,
        "bootstrap": {"type": "stationary (Politis-Romano), paired", "mean_block": BOOT_BLOCK,
                      "reps": BOOT_REPS, "seed": SEED},
        "crisis_exclusion": excl,
        "grid": grid,
        "grid_summary": grid_summary,
        "blocks_5y": blocks,
    }
    figs = make_figures(W, rets, choice, res, grid)
    res["figures"] = {k: S.rel(v) for k, v in figs.items()}
    return res


# --------------------------------------------------------------------------------- report


def pct(x, d=1):
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x * 100:.{d}f}%"


def num(x, d=2):
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.{d}f}"


def fmt_be(x):
    if x is None:
        return "none (loses gross)"
    if x == float("inf"):
        return "> 5000 bp"
    return f"{x:.1f} bp"


def report(res: dict) -> str:
    M = res["metrics"]
    ch = res["chosen_params"]
    P = res["periods"]
    L = []
    w = L.append

    def name(s):
        if s == "buy_and_hold":
            return "buy and hold"
        return f"{base(s)} monthly" if is_monthly(s) else f"{s} weekly"

    def main_table(pname, cost):
        w("| Strategy | Ann. return | Vol | Sharpe | Sortino | Max DD | Calmar | Alpha (ann.) | NW t | Beta "
          "| % in mkt | Switches | Turnover/yr |")
        w("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for s in STRATS:
            m = M[pname][s][str(cost)]
            w(f"| {name(s)} | {pct(m['ann_return'])} | {pct(m['ann_vol'])} | {num(m['sharpe'])} | "
              f"{num(m['sortino'])} | {pct(m['max_dd'])} | {num(m['calmar'])} | {pct(m['alpha_ann'], 2)} | "
              f"{num(m['alpha_t_nw'])} | {num(m['beta'])} | {pct(m['pct_in_market'])} | {m['n_switches']} | "
              f"{num(m['turnover_ann'], 2)} |")

    sig = res["significance_test"]
    be = res["break_even_cost_bp"]
    tbh = M["test"]["buy_and_hold"]["0"]
    tb = M["test"]["binary"]["0"]
    tb5 = M["test"]["binary"]["5"]
    ex = res["crisis_exclusion"]
    both = ex["gfc_2008+covid_2020"]["test"]
    gs = res["grid_summary"]

    w("# T9 · Evaluation: risk-adjusted performance, significance, transaction costs")
    w("")
    w("Code: `final/backtest/evaluate.py`. Output: `final/backtest/results.json` (every number below), "
      "figures `final/figures/t9_*.png`. Tests: `final/tests/test_evaluate.py`.")
    w("Reproduce: `uv run python final/backtest/evaluate.py` (a few seconds; the bootstrap uses a fixed seed).")
    w("")
    w("Frozen rules from T8 (not re-chosen here): binary " + str(ch["binary"]) + ", linear " + str(ch["linear"])
      + ", change " + str(ch["change"]) + ". Monthly variant (T11's `build_monthly`, same frozen k, z over 36 "
      "month-end samples, trade at the next trading day's close): binary " + str(ch["binary_monthly"]) + ", linear "
      + str(ch["linear_monthly"]) + ". There is no monthly `change` rule: `build_monthly` supports only the "
      "z-based rules. The monthly linear rule uses 36 months in place of its weekly W = 252 days.")
    w("")

    # verdict first
    w("## Verdict (plain English)")
    w("")
    w("**Do we beat the market on a risk-adjusted basis?** Over 2006–2025, yes on paper. The binary rule "
      f"earned a Sharpe of {num(tb['sharpe'])} against {num(tbh['sharpe'])} for buy and hold, with a CAPM alpha "
      f"of {pct(tb['alpha_ann'], 2)} a year (NW t = {num(tb['alpha_t_nw'])}) and a max drawdown of "
      f"{pct(tb['max_dd'])} against {pct(tbh['max_dd'])}. The linear and change rules also beat buy and hold, "
      "by less. But:")
    jb = sig["binary"]["0"]
    w("")
    jl, jc = sig["linear"]["0"], sig["change"]["0"]
    pj = jb['jobson_korkie_memmel']['p_two_sided']
    w(f"- **Only the weekly binary rule is (barely) significant, and only nominally.** Its Jobson–Korkie–Memmel "
      f"p-value is {num(pj, 3)}, the block-bootstrap 95% CI for the Sharpe difference is "
      f"[{num(jb['stationary_bootstrap']['ci95'][0])}, {num(jb['stationary_bootstrap']['ci95'][1])}] "
      f"(bootstrap p = {num(jb['stationary_bootstrap']['p_two_sided'], 3)}) and its alpha has NW t = "
      f"{num(jb['alpha_t_nw'])}. With three weekly rules tested, a Bonferroni adjustment puts the JK p at "
      f"{num(min(1.0, 3 * pj), 2)} ({num(min(1.0, 5 * pj), 2)} counting the two monthly variants too). Linear (JK p {num(jl['jobson_korkie_memmel']['p_two_sided'], 2)}) and change "
      f"(JK p {num(jc['jobson_korkie_memmel']['p_two_sided'], 2)}) are not significant.")
    w(f"- **The edge rests on two episodes.** Hold the market through Sep 2008–Feb 2009 and Mar–Apr 2020 and "
      f"the test Sharpes fall to {num(both['binary']['0']['sharpe'])} (binary), {num(both['linear']['0']['sharpe'])} "
      f"(linear) and {num(both['change']['0']['sharpe'])} (change), against {num(both['buy_and_hold']['0']['sharpe'])} "
      "for buy and hold, and binary's JK p-value rises to "
      f"{num(both['binary']['0']['jk_p'], 2)}. Outside those two crises the rules at best match the market. "
      f"Removing Sep 2008–Feb 2009 alone takes binary to {num(ex['gfc_2008']['test']['binary']['0']['sharpe'])} "
      f"(p {num(ex['gfc_2008']['test']['binary']['0']['jk_p'], 2)}).")
    w(f"- **It lost in training.** On 1990–2005 every rule trailed buy and hold "
      f"(binary {num(M['train']['binary']['0']['sharpe'])} vs {num(M['train']['buy_and_hold']['0']['sharpe'])}), and "
      f"none of the 21 grid settings beat it. Across the grid, train and test Sharpes are "
      f"{'negatively' if gs['spearman_train_test'] < 0 else 'weakly'} rank-correlated (Spearman "
      f"{num(gs['spearman_train_test'])}), so the in-sample choice told us little about out-of-sample results.")
    bm, bm5 = M["test"]["binary_monthly"]["0"], M["test"]["binary_monthly"]["5"]
    jm = sig["binary_monthly"]["0"]
    exm = ex["gfc_2008"]["test"]["binary_monthly"]["0"]
    ctm = res["crisis_timing"]
    g_m = [sp for sp in ctm["gfc_2008"]["spells"]["binary_monthly"] if sp["exit"] >= "2008-06-01"]
    w(f"- **The monthly schedule (the one the live portfolio runs) rests on one episode, not two.** Binary "
      f"monthly has a test Sharpe of {num(bm['sharpe'])} (alpha {pct(bm['alpha_ann'], 2)}, NW t "
      f"{num(bm['alpha_t_nw'])}), JK–Memmel p = {num(jm['jobson_korkie_memmel']['p_two_sided'], 3)}, bootstrap "
      f"95% CI [{num(jm['stationary_bootstrap']['ci95'][0])}, {num(jm['stationary_bootstrap']['ci95'][1])}], "
      f"bootstrap p = {num(jm['stationary_bootstrap']['p_two_sided'], 3)}: not significant at 5%. "
      "It never left the market in 2020: the noise spike started and ended inside March, "
      "so the month-end samples (Feb 28, z = 0.96; Mar 31, z = 1.44, after the Fed's Treasury purchases had "
      f"pulled noise back down) both missed it, and its max drawdown is {pct(bm['max_dd'])}. All of its edge is "
      f"2008: it was out from {g_m[0]['exit']} to {g_m[0]['reentry']} (market {pct(g_m[0]['market_return_while_out'])} "
      f"over that stretch), re-entering a week before the 2009-03-09 bottom. Hold the market over Sep 2008–Feb 2009 "
      f"and its Sharpe is {num(exm['sharpe'])} (p {num(exm['jk_p'], 2)}). In training it was worse than weekly "
      f"(Sharpe {num(M['train']['binary_monthly']['0']['sharpe'])}, against {num(M['train']['binary']['0']['sharpe'])} "
      f"weekly and {num(M['train']['buy_and_hold']['0']['sharpe'])} for buy and hold). Monthly linear does better "
      f"than weekly linear in the test ({num(M['test']['linear_monthly']['0']['sharpe'])}, JK p "
      f"{num(sig['linear_monthly']['0']['jobson_korkie_memmel']['p_two_sided'], 2)}) for the same reason: it was "
      f"out for most of Dec 2007–Mar 2009. Without that, it scores "
      f"{num(ex['gfc_2008']['test']['linear_monthly']['0']['sharpe'])}.")
    w("")
    w("**Do transaction fees hurt too much?** No, not at realistic costs. The rules trade rarely "
      f"(binary: {tb['n_switches']} switches in 20 years, turnover {num(tb['turnover_ann'], 1)}× a year), so "
      f"at 5 bp per unit traded the binary test Sharpe only falls from {num(tb['sharpe'])} to {num(tb5['sharpe'])}. "
      f"The test break-even costs (where the rule's Sharpe falls to buy and hold's) are "
      f"{fmt_be(be['test']['binary'])} for binary, {fmt_be(be['test']['linear'])} for linear and "
      f"{fmt_be(be['test']['change'])} for change, all far above the 1–5 bp it costs to switch a broad ETF "
      "into a T-bill ETF. The monthly schedule trades even less "
      f"({bm['n_switches']} switches, turnover {num(bm['turnover_ann'], 1)}× a year; Sharpe {num(bm['sharpe'])} → "
      f"{num(bm5['sharpe'])} at 5 bp; break-even {fmt_be(be['test']['binary_monthly'])}). "
      "Costs are not the problem; the problem is that the gross edge is thin evidence.")
    w("")
    w("Bottom line: the weekly signal behaved like a crisis hedge that worked twice (2008, 2020), cheaply. "
      "The monthly version, which is what the live portfolio runs, caught only 2008 and missed the 2020 crash "
      "entirely, because a month-end sample cannot see a spike that lasts three weeks. "
      "This is consistent with the Hu–Pan–Wang liquidity story, but with one or two events and a negative "
      "training record we can't distinguish skill from luck, and we would not claim either version beats the market.")
    w("")

    w("## Weekly vs monthly schedule (test period 2006–2025)")
    w("")
    w("| Rule | Schedule | Sharpe | Sharpe 5 bp | Alpha (NW t) | Max DD | % in mkt | Switches | Turnover/yr "
      "| JK p | Bootstrap 95% CI | Bootstrap p | Break-even | Sharpe ex-2008 | Sharpe ex-2008 & 2020 |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    m0 = M["test"]["buy_and_hold"]["0"]
    w(f"| buy and hold | - | {num(m0['sharpe'])} | {num(m0['sharpe'])} | - | {pct(m0['max_dd'])} | 100.0% | 0 | 0 "
      "| - | - | - | - | " + num(m0['sharpe']) + " | " + num(m0['sharpe']) + " |")
    for r_ in ("binary", "linear", "change"):
        for s_ in (r_, r_ + "_monthly"):
            if s_ not in M["test"]:
                w(f"| {r_} | monthly | not available (`build_monthly` has no `change` rule) |"
                  + " |" * 14)
                continue
            m, m5, g = M["test"][s_]["0"], M["test"][s_]["5"], sig[s_]["0"]
            w(f"| {r_} | {'monthly' if is_monthly(s_) else 'weekly'} | {num(m['sharpe'])} | {num(m5['sharpe'])} | "
              f"{pct(m['alpha_ann'], 2)} ({num(m['alpha_t_nw'])}) | {pct(m['max_dd'])} | {pct(m['pct_in_market'])} | "
              f"{m['n_switches']} | {num(m['turnover_ann'], 2)} | {num(g['jobson_korkie_memmel']['p_two_sided'], 3)} | "
              f"[{num(g['stationary_bootstrap']['ci95'][0])}, {num(g['stationary_bootstrap']['ci95'][1])}] | "
              f"{num(g['stationary_bootstrap']['p_two_sided'], 3)} | {fmt_be(be['test'][s_])} | "
              f"{num(ex['gfc_2008']['test'][s_]['0']['sharpe'])} | {num(both[s_]['0']['sharpe'])} |")
    w("")
    w("\"ex-2008\" holds the market over 2008-09-01 → 2009-02-28; \"ex-2008 & 2020\" also over 2020-03-01 → "
      "2020-04-30 (crisis exclusion, below).")
    w("")
    w("### Exit and re-entry around the two crises")
    w("")
    w("Dates are trade dates (the weight changes at that day's close). Market drawdown is the market's "
      "decline from its running peak at that close. \"Market while out\" is the market return from the exit "
      "close to the re-entry close, i.e. what the rule avoided (negative) or missed (positive). Only spells that "
      "overlap Sep 2008–Mar 2009 or Feb–Apr 2020 are shown. Market bottoms: 2009-03-09 (drawdown "
      f"{pct(res['crisis_timing']['gfc_2008']['market_dd_at_bottom'])}) and 2020-03-23 "
      f"({pct(res['crisis_timing']['covid_2020']['market_dd_at_bottom'])}).")
    w("")
    w("| Crisis | Rule | Schedule | Exit | Mkt DD at exit | Re-entry | Mkt DD at re-entry | Market while out "
      "| Exit vs bottom | Re-entry vs bottom |")
    w("|---|---|---|---|---|---|---|---|---|---|")
    core = {"gfc_2008": ("2008-09-01", "2009-03-31"), "covid_2020": ("2020-02-15", "2020-04-30")}
    for crisis, (clo, chi) in core.items():
        ct = res["crisis_timing"][crisis]
        for s_ in ("binary", "binary_monthly", "linear", "linear_monthly", "change"):
            sps = [sp for sp in ct["spells"][s_] if sp["exit"] <= chi and (sp["reentry"] or "9999") >= clo]
            sched = "monthly" if is_monthly(s_) else "weekly"
            if not sps:
                w(f"| {crisis} | {base(s_)} | {sched} | no exit | | | | | | |")
            for sp in sps:
                w(f"| {crisis} | {base(s_)} | {sched} | {sp['exit']} | {pct(sp['market_dd_at_exit'])} | "
                  f"{sp['reentry']} | {pct(sp.get('market_dd_at_reentry'))} | "
                  f"{pct(sp.get('market_return_while_out'))} | {'after' if sp['exit_after_bottom'] else 'before'} | "
                  f"{'after' if sp.get('reentry_after_bottom') else 'before'} |")
    w("")
    w("What the month-end schedule does:")
    w("")
    w("- **2020: no exit at all.** Daily noise crossed the weekly trigger in early March, peaked at 4.43 bp on "
      "2020-03-18 and was back to 1.98 bp by 2020-03-31. The February and March month-end samples gave z = 0.96 "
      "and 1.44, below k = 2. So the monthly rule neither exited before the 2020-03-23 bottom nor after it. "
      "It simply held the market through the −34% drawdown. A month-end exit *after* the bottom never happened "
      "here, but only because the spike had already faded by Mar 31.")
    w("- **2008–09: an earlier exit and a lucky re-entry.** Month-end noise had been elevated since late 2007 "
      "(z > 2 at most month-ends from Nov 2007 on). The monthly rule was out Dec 2007–May 2008 and again from "
      "2008-07-01, eleven weeks before the weekly rule, until 2009-03-02, when the February month-end z dropped "
      "to 1.75. That re-entry came five trading days before the 2009-03-09 bottom, at a market drawdown of −53%. "
      "The weekly rule re-entered on 2009-02-19, also before the bottom.")
    w("- Neither schedule exited after a market bottom in these two episodes. The monthly schedule's risk is "
      "missing a short crisis completely, not exiting late.")
    w("")

    for pname, title in (("test", "Test period"), ("train", "Training period"), ("full", "Full period")):
        a, b = P[pname]
        w(f"## {title} ({a} → {b})")
        w("")
        w("Gross (0 bp):")
        w("")
        main_table(pname, 0)
        w("")
        if pname == "test":
            w("Net of 5 bp per unit of |Δw|:")
            w("")
            main_table(pname, 5)
            w("")
    w("Definitions: annual return is the CAGR; vol is the annualized daily sd; Sharpe and Sortino use daily "
      "excess returns over rf (Sortino's downside deviation is the root mean square of negative excess returns); "
      "Calmar = CAGR / |max DD|; alpha and beta come from an OLS of daily excess returns on market excess returns, "
      "alpha × 252, Newey–West t with floor(4(T/100)^(2/9)) lags; % in market is the mean weight; switches count "
      "days the weight changed; turnover is Σ|Δw| per year.")
    w("")

    w("## Significance (test period vs buy and hold)")
    w("")
    w("| Rule | Cost | Sharpe diff | JK–Memmel z | p (2-sided) | Bootstrap 95% CI | Bootstrap p | Alpha (ann.) | Alpha NW t |")
    w("|---|---|---|---|---|---|---|---|---|")
    for s in RULES:
        for c in ("0", "5"):
            g = sig[s][c]
            jk, bs = g["jobson_korkie_memmel"], g["stationary_bootstrap"]
            w(f"| {s} | {c} bp | {num(jk['sr_diff_ann'])} | {num(jk['z'])} | {num(jk['p_two_sided'], 3)} | "
              f"[{num(bs['ci95'][0])}, {num(bs['ci95'][1])}] | {num(bs['p_two_sided'], 3)} | "
              f"{pct(g['alpha_ann'], 2)} | {num(g['alpha_t_nw'])} |")
    w("")
    bsm = res["bootstrap"]
    w(f"- Jobson–Korkie with Memmel's (2003) correction, on daily excess returns. It assumes iid normal "
      "returns; daily returns are fat-tailed and volatility clusters, so treat it as a rough guide. "
      "(The task brief pointed to `assignment_4/sharpe_difference_test.py`, which isn't in the repo, so the "
      "test is reimplemented in `evaluate.py`.)")
    w(f"- Stationary (Politis–Romano) bootstrap, paired days, mean block {bsm['mean_block']} days, "
      f"{bsm['reps']:,} reps, seed {bsm['seed']}. CI is the percentile interval of the annualized Sharpe difference; "
      "p is the share of recentred draws at least as far from zero as the observed difference.")
    w("- Buy and hold against itself gives a difference of exactly 0, z = 0, p = 1 (checked in the tests).")
    w("- These p-values are for one pre-registered rule each. With three rules (and 21 grid points behind them), a "
      "multiple-testing adjustment would only weaken them.")
    w("")

    w("## Transaction costs")
    w("")
    w("Test period, cost charged per unit of |Δw| on the trade day.")
    w("")
    w("| Rule | Cost (bp) | Ann. return | Sharpe | Alpha (ann.) | Alpha NW t | Sum of costs, 20 y |")
    w("|---|---|---|---|---|---|---|")
    for s in STRATS:
        for c in COSTS_BP:
            if s == "buy_and_hold" and c:
                continue
            m = M["test"][s][str(c)]
            w(f"| {name(s)} | {c} | {pct(m['ann_return'], 2)} | {num(m['sharpe'], 3)} | {pct(m['alpha_ann'], 2)} | "
              f"{num(m['alpha_t_nw'])} | {pct(m['total_cost'], 2)} |")
    w("")
    w("Break-even cost (bp per unit traded) at which the rule's Sharpe equals buy and hold's:")
    w("")
    w("| Rule | Train | Test | Full |")
    w("|---|---|---|---|")
    for s in RULES:
        w(f"| {s} | {fmt_be(be['train'][s])} | {fmt_be(be['test'][s])} | {fmt_be(be['full'][s])} |")
    w("")
    w("Realistic costs: switching a broad US equity ETF (e.g. VTI, SPY) into a T-bill ETF (e.g. BIL, SGOV) "
      "costs about half the bid–ask spread on each leg (around 0.3–1 bp each for these funds in normal "
      "markets) plus a little market impact for a small account, so roughly 1–5 bp per unit of weight moved, "
      "with commissions at zero at most US brokers. Spreads widen in a crisis, which is exactly when these "
      "rules trade, so the 5–10 bp rows are the cautious case. All of them are far below the break-evens.")
    w("")
    w("![Net Sharpe vs cost](../figures/t9_sharpe_vs_cost.png)")
    w("")

    w("## Robustness")
    w("")
    w("### (a) Excluding crises (w forced to 1 over the window)")
    w("")
    w("Gross Sharpe; rows are scenarios, columns strategies. The JK–Memmel p is for the rule vs (unmodified) "
      "buy and hold. Forcing w = 1 changes only the rules, since buy and hold is already fully invested.")
    w("")
    w("| Scenario | Period | " + " | ".join(name(x) for x in STRATS) + " | JK p (binary weekly) "
      "| JK p (binary monthly) |")
    w("|---|---|" + "---|" * (len(STRATS) + 2))
    for pname in ("test", "train", "full"):
        w(f"| none | {pname} | " + " | ".join(num(M[pname][x]['0']['sharpe']) for x in STRATS) + " | "
          + (num(sig['binary']['0']['jobson_korkie_memmel']['p_two_sided'], 3) if pname == 'test' else '') + " | "
          + (num(sig['binary_monthly']['0']['jobson_korkie_memmel']['p_two_sided'], 3) if pname == 'test' else '')
          + " |")
    for scen in ("gfc_2008", "covid_2020", "gfc_2008+covid_2020", "ltcm_1998"):
        for pname in ("test", "train", "full"):
            if pname not in ex[scen]:
                continue
            r = ex[scen][pname]
            jkp = num(r["binary"]["0"].get("jk_p"), 3) if pname == "test" else ""
            jkm = num(r["binary_monthly"]["0"].get("jk_p"), 3) if pname == "test" else ""
            w(f"| {scen} | {pname} | " + " | ".join(num(r[x]['0']['sharpe']) for x in STRATS)
              + f" | {jkp} | {jkm} |")
    w("")
    w(f"Oct 1987 is not in any scored period (scoring starts 1990-02-02) and every rule is in warm-up then "
      f"(minimum weight in Oct 1987: {', '.join(f'{k} {v:g}' for k, v in ex['oct_1987_min_weight'].items())}), "
      "so it has no effect. Windows: " + "; ".join(f"{k} {v[0]}→{v[1]}" for k, v in CRISES.items()) + ".")
    w("")
    w("### (b) The training grid, out of sample")
    w("")
    w(f"All 21 settings, scored gross on train and test without re-choosing. Buy and hold: train "
      f"{num(M['train']['buy_and_hold']['0']['sharpe'], 3)}, test {num(tbh['sharpe'], 3)}.")
    w("")
    w("| Rule | Params | Train Sharpe | Test Sharpe | Test Sharpe (5 bp) | Full Sharpe | Test ex-crises |")
    w("|---|---|---|---|---|---|---|")
    for g in res["grid"]:
        p = ", ".join(f"{k}={v:g}" for k, v in g["params"].items())
        mark = " **(chosen)**" if g["params"] == ch[g["rule"]] else ""
        w(f"| {g['rule']} | {p}{mark} | {num(g['train_sharpe'], 3)} | {num(g['test_sharpe'], 3)} | "
          f"{num(g['test_sharpe_5bp'], 3)} | {num(g['full_sharpe'], 3)} | {num(g['test_sharpe_ex_crises'], 3)} |")
    w("")
    w(f"- Beat buy and hold in training: {gs['n_beat_bh_train']} of 21. In the test: {gs['n_beat_bh_test']} of 21 "
      f"gross, {gs['n_beat_bh_test_5bp']} of 21 at 5 bp.")
    w(f"- Test Sharpe range across the grid: {num(gs['test_sharpe_min'])} to {num(gs['test_sharpe_max'])} "
      f"(median {num(gs['test_sharpe_median'])}). Spearman rank correlation of train and test Sharpe: "
      f"{num(gs['spearman_train_test'])}.")
    w(f"- Holding the market through Sep 2008–Feb 2009 and Mar–Apr 2020, {gs['n_beat_bh_test_ex_crises']} of 21 "
      f"settings still beat buy and hold in the test (median Sharpe {num(gs['test_sharpe_ex_crises_median'])} vs "
      f"{num(tbh['sharpe'])}); see the last column.")
    w("- Reading: the sign of the result depends on the period, not on the grid point. In 1990–2005 every "
      "setting loses; in 2006–2025 nearly every setting wins, and nearly all of that comes from the two crises. "
      "Which setting wins by how much is fragile: the training ranking is negatively related to the test ranking, "
      f"so where the frozen choices landed (test rank of 21: binary {gs['chosen_test_rank']['binary']}, "
      f"linear {gs['chosen_test_rank']['linear']}, change {gs['chosen_test_rank']['change']}) owes nothing to "
      "skill in selection.")
    w("")
    w("![Robustness grid](../figures/t9_robustness_grid.png)")
    w("")
    w("### (c) Sharpe by 5-year block (gross; switches in brackets)")
    w("")
    w("| Block | " + " | ".join(name(x) for x in STRATS) + " |")
    w("|---|" + "---|" * len(STRATS))
    for bl in res["blocks_5y"]:
        w(f"| {bl['start'][:4] if bl['start'] != '1990-02-02' else '1990-02'}–{bl['end'][:4]} | "
          f"{num(bl['buy_and_hold'])} | "
          + " | ".join(f"{num(bl[x])} ({bl[x + '_switches']})" for x in RULES) + " |")
    w("")
    wins = [f"{bl['start'][:4]}–{bl['end'][:4]}" for bl in res["blocks_5y"]
            if bl["binary"] > bl["buy_and_hold"] + 0.005]
    ties = [f"{bl['start'][:4]}–{bl['end'][:4]}" for bl in res["blocks_5y"]
            if abs(bl["binary"] - bl["buy_and_hold"]) <= 0.005]
    w(f"The weekly binary rule beats buy and hold in {len(wins)} of {len(res['blocks_5y'])} blocks "
      f"({', '.join(wins)}), ties in {len(ties)} ({', '.join(ties)}; it did not trade) and loses in the rest. "
      "The two big wins are the blocks containing 2008 and 2020; 2021–2025 is a smaller win.")
    mw = [f"{bl['start'][:4]}–{bl['end'][:4]}" for bl in res["blocks_5y"]
          if bl["binary_monthly"] > bl["buy_and_hold"] + 0.005]
    w(f"The monthly binary rule beats buy and hold only in {', '.join(mw)}; elsewhere it roughly ties or "
      "trails slightly (it rarely trades), and it clearly loses in 1996–2000.")
    w("")
    w("## Figures")
    w("")
    w("![Test equity curves](../figures/t9_equity_test.png)")
    w("")
    w("![Test drawdowns](../figures/t9_drawdowns_test.png)")
    w("")
    w("## Caveats")
    w("")
    w("- Two episodes carry the test result; with n = 2 the significance tests can't rescue it, and the "
      "bootstrap (which resamples 20-day blocks) understates how lumpy the evidence is.")
    w("- The market proxy is the French value-weighted market (no fees, no tracking error); an ETF would be a "
      "few bp a year worse for both legs. The T-bill leg earns the French 1-month bill rate, a little more than a "
      "T-bill ETF nets after fees.")
    w("- Costs are modeled as linear in |Δw|; no market impact, taxes or borrowing (weights stay in [0, 1]).")
    return "\n".join(L) + "\n"


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, float) and (np.isnan(o) or np.isinf(o)):
        return None if np.isnan(o) else "inf"
    if isinstance(o, (np.floating,)):
        return _clean(float(o))
    if isinstance(o, (np.integer,)):
        return int(o)
    return o


def main() -> None:
    res = evaluate()
    RESULTS_JSON.write_text(json.dumps(_clean(res), indent=2) + "\n")
    REPORT_MD.parent.mkdir(parents=True, exist_ok=True)
    REPORT_MD.write_text(report(res))
    print(f"wrote {S.rel(RESULTS_JSON)}, {S.rel(REPORT_MD)}, figures: {list(res['figures'].values())}")


if __name__ == "__main__":
    main()
