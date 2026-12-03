"""Tests for final/backtest/strategy.py (task T8).

Run from the repo root:  uv run --with pytest pytest final/tests/test_strategy.py
"""

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

BT = Path(__file__).resolve().parents[1] / "backtest"
sys.path.insert(0, str(BT))
import strategy as S  # noqa: E402

CONFIGS = [
    ("binary", {"k": 1.0, "W": 252}),
    ("binary", {"k": 2.0, "W": 756}),
    ("linear", {"k1": 1.0, "k2": 2.5, "W": 252}),
    ("change", {"W": 252}),
    ("change", {"W": 756}),
]


@pytest.fixture(scope="module")
def rets():
    return S.load_returns()


@pytest.fixture(scope="module")
def noise(rets):
    return S.align_noise(S.load_noise(), rets.index)


@pytest.fixture(scope="module")
def choice():
    return json.loads((BT / "train_choice.json").read_text())


# (a) no look-ahead -----------------------------------------------------------------------


@pytest.mark.parametrize("rule,params", CONFIGS)
@pytest.mark.parametrize("cut", ["1995-06-14", "2008-09-17", "2008-10-08", "2020-03-11", "2024-05-31"])
def test_no_lookahead(noise, rule, params, cut):
    """Perturbing noise after t never changes w at dates <= t+1 (t+1 = next trading day)."""
    base = S.build(rule, params, noise)["w_market"]
    t = pd.Timestamp(cut)
    rng = np.random.default_rng(0)
    after = noise.index > t
    for scale in (0.0, 50.0):  # wipe the future to a constant, or blow it up with noise
        pert = noise.copy()
        pert[after] = 1.0 if scale == 0 else noise[after] + rng.normal(0, scale, after.sum()) ** 2
        w = S.build(rule, params, pert)["w_market"]
        pos = noise.index.get_loc(t)
        upto = noise.index[: pos + 2]  # dates <= t+1
        pd.testing.assert_series_equal(base.loc[upto], w.loc[upto])


def test_alignment_is_asof_backward(noise):
    raw = S.load_noise()
    # 9/11 gap: calendar days 2001-09-17..20 carry the 2001-09-10 value, never 2001-09-21's.
    for d in ["2001-09-17", "2001-09-18", "2001-09-19", "2001-09-20"]:
        assert noise[d] == raw["2001-09-10"]
    assert noise["2001-09-21"] == raw["2001-09-21"]
    # every aligned value equals the last raw value on or before that date
    sample = noise.index[::97]
    for d in sample:
        assert noise[d] == raw.loc[:d].iloc[-1]


# (b) weights change only on trade days -------------------------------------------------------


@pytest.mark.parametrize("rule,params", CONFIGS)
def test_changes_only_on_trade_days(noise, rule, params):
    w = S.build(rule, params, noise)["w_market"]
    changed = w.index[w.diff().abs() > 1e-12]
    trade_days = set(S.schedule(noise.index)["trade_date"])
    assert len(changed) > 0
    assert set(changed) <= trade_days


def test_schedule(rets):
    sch = S.schedule(rets.index)
    cal = rets.index
    for sig, trade in sch.itertuples(index=False):
        assert sig.weekday() <= 2  # Wednesday, or earlier in the week if Wednesday was closed
        nxt = cal[cal.get_loc(sig) + 1]
        assert trade == nxt
    # normal weeks: Wednesday -> Thursday
    assert (sch["signal_date"].dt.weekday == 2).mean() > 0.97
    # Thanksgiving 2025: signal Wed 11-26, trade Fri 11-28
    row = sch[sch["signal_date"] == "2025-11-26"].iloc[0]
    assert row["trade_date"] == pd.Timestamp("2025-11-28")
    # 9/11 week: market closed Tue-Fri, signal Mon 09-10, trade Mon 09-17
    row = sch[sch["signal_date"] == "2001-09-10"].iloc[0]
    assert row["trade_date"] == pd.Timestamp("2001-09-17")


def test_weight_equals_target_at_signal_date(noise):
    rule, params = "binary", {"k": 1.0, "W": 252}
    target, _ = S.target_weight(rule, params, noise)
    w = S.build(rule, params, noise)["w_market"]
    sch = S.schedule(noise.index)
    sch = sch[sch["signal_date"].isin(target.dropna().index)]
    assert (w.loc[sch["trade_date"]].to_numpy() == target.loc[sch["signal_date"]].to_numpy()).all()


# (c) buy and hold reproduces cumulative rm ---------------------------------------------------


def test_buy_and_hold_is_market(noise, rets):
    w = S.build("buy_and_hold", {}, noise)["w_market"]
    assert (w == 1.0).all()
    r = S.portfolio_returns(w, rets).loc[: noise.index[-1]]
    m = rets["rm"].loc[r.index]
    np.testing.assert_allclose((1 + r["rp"]).prod(), (1 + m).prod(), rtol=1e-12)
    np.testing.assert_allclose(r["rp"].to_numpy(), m.to_numpy(), atol=1e-15)


def test_portfolio_return_timing(rets):
    """Weight on row d earns day d+1's return."""
    idx = rets.index[:5]
    w = pd.Series([1.0, 0.0, 1.0, 0.0, 1.0], index=idx)
    r = S.portfolio_returns(w, rets.loc[idx])
    assert list(r.index) == list(idx[1:])
    np.testing.assert_allclose(r["rp"].to_numpy(), [rets.rm.iloc[1], rets.rf.iloc[2], rets.rm.iloc[3], rets.rf.iloc[4]])


# (d) z-score uses only the window ending at t ---------------------------------------------


@pytest.mark.parametrize("W", S.WINDOWS)
def test_zscore_window(noise, W):
    z = S.zscore(noise, W)
    assert z.iloc[: W - 1].isna().all() and pd.notna(z.iloc[W - 1])
    for pos in [W - 1, W + 10, 3000, 5500, len(noise) - 1]:
        win = noise.iloc[pos - W + 1 : pos + 1].to_numpy()
        manual = (win[-1] - win.mean()) / win.std(ddof=1)
        assert z.iloc[pos] == pytest.approx(manual, rel=1e-9)
        # values outside the window (before or after) do not matter
        pert = noise.copy()
        pert.iloc[: pos - W + 1] = 99.0
        pert.iloc[pos + 1 :] = 99.0
        assert S.zscore(pert, W).iloc[pos] == pytest.approx(z.iloc[pos], rel=1e-9)


def test_change_flag_window(noise):
    W = 252
    flag = S.change_flag(noise, W)
    d = noise - noise.shift(S.CHANGE_LAG)
    for pos in [S.CHANGE_LAG + W - 1, 4000, len(noise) - 1]:
        q = np.quantile(d.iloc[pos - W + 1 : pos + 1].to_numpy(), S.CHANGE_Q)  # linear interp, as pandas
        assert flag.iloc[pos] == float(d.iloc[pos] > q)


# (e) output schema ----------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["buy_and_hold", "binary", "linear", "change"])
def test_output_schema(name, rets):
    df = pd.read_csv(BT / f"weights_{name}.csv", dtype={"date": str})
    assert list(df.columns) == ["date", "noise_bp", "z", "w_market"]
    assert df["date"].str.fullmatch(r"\d{4}-\d{2}-\d{2}").all()
    assert df["date"].is_monotonic_increasing and df["date"].is_unique
    assert df["date"].iloc[0] == "1987-01-02" and df["date"].iloc[-1] == "2025-12-31"
    # dates are exactly the trading calendar over that span
    cal = rets.loc["1987-01-02":"2025-12-31"].index.strftime("%Y-%m-%d")
    assert list(df["date"]) == list(cal)
    assert df["noise_bp"].notna().all() and df["w_market"].notna().all()
    assert df["w_market"].between(0, 1).all()
    if name in ("binary", "change", "buy_and_hold"):
        assert set(df["w_market"].unique()) <= {0.0, 1.0}


def test_train_choice(choice):
    assert set(choice["chosen"]) == {"binary", "linear", "change"}
    assert choice["train_period"][1] == "2005-12-31"
    grid = choice["grid"]
    assert len(grid) == 1 + len(S.grid())
    for rule, c in choice["chosen"].items():
        best = max(g["sharpe"] for g in grid if g["rule"] == rule)
        assert c["train_sharpe"] == best


def test_frozen_choice_matches_weights(noise, choice):
    for rule in S.RULES:
        w = S.build(rule, choice["chosen"][rule]["params"], noise)["w_market"]
        saved = pd.read_csv(BT / f"weights_{rule}.csv", parse_dates=["date"]).set_index("date")["w_market"]
        np.testing.assert_allclose(saved.to_numpy(), w.to_numpy(), atol=1e-6)
