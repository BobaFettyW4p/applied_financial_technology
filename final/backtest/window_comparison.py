"""T9b · z-window comparison for the weekly binary rule (extra to T9; not the frozen rule).

The live portfolio uses a 52-week (1-year) window, chosen by the team after seeing results; the frozen T8 rule is
W = 756 trading days (151 weekly samples). This runs both, plus 104 weeks, on the authors' series with the same
frozen k = 2 and 5 bp costs, and reports train / test / test-crisis-free numbers.

    uv run python -m final.backtest.window_comparison
Writes final/backtest/window_comparison.json and final/reports/t9b_window_comparison.md.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from final.backtest import evaluate as E
from final.backtest import strategy as S

OUT_JSON = E.BT / "window_comparison.json"
OUT_MD = E.ROOT / "final/reports/t9b_window_comparison.md"
WEEKS = (52, 104, 151)
COST_BP = 5.0


def run() -> dict:
    rets = E.load_returns()
    noise = S.load_noise(E.ROOT / "final/data/processed/noise_authors.csv")
    choice = E.load_choice()
    pers = E.periods(choice)
    k = choice["chosen"]["binary"]["params"]["k"]
    W = {w: S.build_monthly("binary", {"k": k}, noise, rets.index, w, sampling="weekly")["w_market"] for w in WEEKS}
    W["frozen_daily_756"] = E.load_weights("binary")
    bh = pd.Series(1.0, index=rets.index)
    excl = [E.CRISES["gfc_2008"], E.CRISES["covid_2020"]]
    out = {"k": k, "cost_bp": COST_BP, "rows": {}}
    for name, w in {"buy_and_hold": bh, **{(f"{x}w" if isinstance(x, int) else x): w for x, w in W.items()}}.items():
        row = {}
        for per, (a, b) in pers.items():
            r = E.portfolio_returns(w, rets, COST_BP)
            r = r[(r.index >= a) & (r.index <= b)]
            m = E.metrics(r)
            row[per] = {key: m[key] for key in ("sharpe", "max_dd", "ann_return", "n_switches", "pct_in_market")}
            if per == "test":
                bhr = E.portfolio_returns(bh, rets, COST_BP)
                bhr = bhr[(bhr.index >= a) & (bhr.index <= b)]
                row["test_jk_p_vs_bh"] = E.jk_memmel(r["ex"].to_numpy(), bhr["ex"].to_numpy())["p_two_sided"]
                keep = pd.Series(True, index=r.index)
                for s, e in excl:
                    keep &= ~((r.index >= s) & (r.index <= e))
                row["test_ex_gfc_covid_sharpe"] = E.sharpe(r.loc[keep, "ex"])
        out["rows"][name] = row
    return out


def report(res: dict) -> str:
    a, b = res["rows"]["52w"], res["rows"]["151w"]
    L = ["# T9b · z-window comparison, weekly binary rule (extra; not the frozen rule)", "",
         "## Short answer", "",
         "The live portfolio uses a **52-week (1-year) window**. The team chose it after seeing the results, so it is "
         "not the rule T8 froze (W = 756 days, 151 weekly samples). On the authors' series it is the weaker of the "
         "two in the 2006–2025 test (Sharpe {s52:.2f} vs {s151:.2f}, max drawdown {d52:.0%} vs {d151:.0%}; the 52-week edge over "
         "buy-and-hold is not significant, JK p = {p52:.2f}). Unadjusted for the several variants tried. The deck should show the frozen rule as the headline and the "
         "1-year window as a labelled variant.".format(
             s52=a["test"]["sharpe"], s151=b["test"]["sharpe"], d52=a["test"]["max_dd"], d151=b["test"]["max_dd"],
             p52=a["test_jk_p_vs_bh"]), "",
         f"k = {res['k']} for all rows (frozen, not re-tuned); costs {res['cost_bp']:.0f} bp per unit turnover. "
         "`NNw` = z over the trailing NN Wednesday samples. `frozen_daily_756` is T9's weekly binary (z over 756 daily "
         "values, sampled each Wednesday).", "",
         "| Variant | Train Sharpe | Test Sharpe | Test max DD | Test switches | Test JK p vs B&H | Test Sharpe ex-GFC/Covid |",
         "|---|---|---|---|---|---|---|"]
    for name, r in res["rows"].items():
        L.append(f"| {name} | {r['train']['sharpe']:.2f} | {r['test']['sharpe']:.2f} | {r['test']['max_dd']:.1%} | "
                 f"{r['test']['n_switches']} | " + (f"{r['test_jk_p_vs_bh']:.3f}" if "test_jk_p_vs_bh" in r else "n/a") +
                 f" | {r['test_ex_gfc_covid_sharpe']:.2f} |")
    L += ["", "Numbers: `backtest/window_comparison.json`. Reproduce: `uv run python -m final.backtest.window_comparison`.", ""]
    return "\n".join(L)


if __name__ == "__main__":
    res = run()
    OUT_JSON.write_text(json.dumps(res, indent=2, default=float) + "\n")
    OUT_MD.write_text(report(res))
    print(OUT_MD.read_text())
