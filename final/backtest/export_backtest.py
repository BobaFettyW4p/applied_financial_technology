"""Export the backtest history for the noise-portfolio MCP server (T10 extension).

Writes `final/agent/backtest.json`: daily signals and a simulated portfolio for 2006-2025 from the
AUTHORS' noise series and T8's frozen weekly binary rule (k, W from `train_choice.json`). It is a
BACKTEST, not live trading: the live portfolio starts 2026-01-02 and lives in `state.json`. The Worker
serves this file only for dates before the live start and labels every answer as backtest.

    uv run python final/backtest/export_backtest.py

Conventions (same as T8/T9): the signal is read at Wednesday's close and traded at the next trading
day's close; `w_market` on row d is the weight held over day d+1's return. Gross of costs (T9: at 5 bp
the weekly binary Sharpe is 0.84 against 0.85, so the difference is small).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from final.backtest import strategy as S  # noqa: E402

OUT = S.ROOT / "final/agent/backtest.json"
START, END = S.TEST  # 2006-01-01 .. 2025-12-31


def build_export() -> dict:
    rets = S.load_returns()
    noise = S.align_noise(S.load_noise(), rets.index)
    choice = json.loads((S.OUT_DIR / "train_choice.json").read_text())
    params = choice["chosen"]["binary"]["params"]  # {"k": 2.0, "W": 756}
    frame = S.build("binary", params, noise)       # noise_bp, z, w_market per day
    r = S.portfolio_returns(frame["w_market"], rets).loc[START:END]

    base_date = frame.index[frame.index < r.index[0]][-1]  # last close before the first return
    capital = 1_000_000.0
    nav = pd.DataFrame({
        "portfolio": capital * (1 + r["rp"]).cumprod(),
        "market": capital * (1 + r["rm"]).cumprod(),
        "rf": capital * (1 + r["rf"]).cumprod(),
    })
    nav.loc[base_date] = capital
    nav = nav.sort_index()

    sig = frame.loc[START:END].dropna(subset=["z"])
    w = frame["w_market"].loc[base_date:END]
    chg = w[w.diff().abs() > 1e-12]
    trades = [{"date": d.strftime("%Y-%m-%d"), "from_w": float(w.shift(1).loc[d]), "to_w": float(v), "cost": 0.0}
              for d, v in chg.items()]

    return {
        "note": ("BACKTEST, NOT LIVE. Simulated with the authors' Hu-Pan-Wang noise series and the frozen "
                 "weekly binary rule. Gross of transaction costs. The live portfolio starts 2026-01-02."),
        "source": "final/data/processed/noise_authors.csv; rule from final/backtest/train_choice.json",
        "rule": {"name": "binary", "k": params["k"], "window_days": params["W"],
                 "schedule": "weekly: signal at Wednesday close, trade at the next trading day's close"},
        "start": nav.index[0].strftime("%Y-%m-%d"),
        "end": nav.index[-1].strftime("%Y-%m-%d"),
        "capital": capital,
        "signals": [{"date": d.strftime("%Y-%m-%d"), "noise_bp": round(float(x.noise_bp), 4),
                     "z": round(float(x.z), 4), "w_market": float(x.w_market)} for d, x in sig.iterrows()],
        "nav": [{"date": d.strftime("%Y-%m-%d"), "portfolio": round(float(x.portfolio), 2),
                 "market": round(float(x.market), 2), "rf": round(float(x.rf), 2)} for d, x in nav.iterrows()],
        "trades": trades,
    }


WHATIF_OUT = S.ROOT / "final/agent/whatif_data.json"


def build_whatif_export() -> dict:
    """Daily market / T-bill returns and the authors' noise (as-of aligned) for the Worker's what_if tool,
    plus the T9b comparison table. Backtest data only; the Worker re-runs the weekly binary rule on it."""
    rets = S.load_returns().loc[:END]
    noise = S.load_noise().reindex(rets.index)  # raw observations only, as the weekly rule uses them
    choice = json.loads((S.OUT_DIR / "train_choice.json").read_text())
    cmp_path = S.ROOT / "final/backtest/window_comparison.json"
    return {
        "note": ("BACKTEST DATA for what_if: the authors' Hu-Pan-Wang noise series and market / T-bill returns. "
                 "Not live results."),
        "start": rets.index[0].strftime("%Y-%m-%d"), "end": rets.index[-1].strftime("%Y-%m-%d"),
        "train": choice["train_period"], "test": [START, END],
        "frozen": {"k": choice["chosen"]["binary"]["params"]["k"],
                   "window_days": choice["chosen"]["binary"]["params"]["W"], "window_weeks": S.WEEKLY_WINDOW},
        "dates": [d.strftime("%Y-%m-%d") for d in rets.index],
        "rm": [round(float(x), 6) for x in rets["rm"]],
        "rf": [round(float(x), 7) for x in rets["rf"]],
        "noise": [None if pd.isna(x) else round(float(x), 4) for x in noise],
        "window_comparison": json.loads(cmp_path.read_text()) if cmp_path.exists() else None,
    }


def main() -> None:
    wi = build_whatif_export()
    WHATIF_OUT.write_text(json.dumps(wi, separators=(",", ":")))
    print(f"wrote {WHATIF_OUT} ({WHATIF_OUT.stat().st_size / 1e3:.0f} KB): {len(wi['dates'])} days")
    data = build_export()
    OUT.write_text(json.dumps(data, separators=(",", ":")))
    nav = data["nav"]
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e3:.0f} KB): {len(data['signals'])} signals, {len(nav)} nav rows, "
          f"{len(data['trades'])} trades, {data['start']} to {data['end']}")
    print(f"portfolio ${nav[-1]['portfolio']:,.0f} vs market ${nav[-1]['market']:,.0f} vs rf ${nav[-1]['rf']:,.0f}")


if __name__ == "__main__":
    main()
