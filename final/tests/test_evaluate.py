"""Tests for final/backtest/evaluate.py (task T9).

Run from the repo root:  uv run --with pytest pytest final/tests/test_evaluate.py
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

BT = Path(__file__).resolve().parents[1] / "backtest"
sys.path.insert(0, str(BT))
import evaluate as E  # noqa: E402


def toy_rets(n=10, rm=0.01, rf=0.0001):
    idx = pd.bdate_range("2020-01-01", periods=n)
    return pd.DataFrame({"rm": rm, "rf": rf}, index=idx)


# cost accounting ------------------------------------------------------------------------


@pytest.mark.parametrize("cost_bp", [1, 5, 20])
@pytest.mark.parametrize("dw", [1.0, 0.4])
def test_single_switch_costs_exactly_c_times_dw(cost_bp, dw):
    rets = toy_rets()
    w = pd.Series(1.0, index=rets.index)
    w.iloc[4:] = 1.0 - dw  # trade at the close of day 4
    gross = E.portfolio_returns(w, rets, 0)
    net = E.portfolio_returns(w, rets, cost_bp)
    diff = gross["rp"] - net["rp"]
    expected = pd.Series(0.0, index=diff.index)
    expected.iloc[expected.index.get_loc(rets.index[4])] = cost_bp / 1e4 * dw
    np.testing.assert_allclose(diff.to_numpy(), expected.to_numpy(), atol=1e-15)
    assert net["cost"].sum() == pytest.approx(cost_bp / 1e4 * dw, abs=1e-15)
    # the new weight earns the next day, not the trade day
    assert net.loc[rets.index[4], "w"] == 1.0
    assert net.loc[rets.index[5], "w"] == pytest.approx(1.0 - dw)


def test_round_trip_costs_twice():
    rets = toy_rets()
    w = pd.Series(1.0, index=rets.index)
    w.iloc[3:6] = 0.0
    r = E.portfolio_returns(w, rets, 10)
    assert r["cost"].sum() == pytest.approx(2 * 10 / 1e4)
    m = E.metrics(r)
    assert m["n_switches"] == 2


def test_buy_and_hold_pays_no_cost():
    rets = toy_rets()
    w = pd.Series(1.0, index=rets.index)
    r = E.portfolio_returns(w, rets, 20)
    np.testing.assert_allclose(r["rp"], rets["rm"].iloc[1:])
    assert r["cost"].sum() == 0


# Sharpe / drawdown on toy series ----------------------------------------------------------


def test_sharpe_known_value():
    ex = np.array([0.01, -0.01] * 50) + 0.001  # mean 0.001
    sd = np.std(ex, ddof=1)
    assert E.sharpe(ex) == pytest.approx(0.001 / sd * np.sqrt(252))
    # alternating +-1% around 0.1% mean: sd ~ 0.01005
    assert E.sharpe(ex) == pytest.approx(0.001 / 0.010050378 * np.sqrt(252), rel=1e-6)


def test_drawdown_known_value():
    rp = pd.Series([0.10, -0.20, 0.05, -0.50, 1.0])
    # wealth 1.1, 0.88, 0.924, 0.462, 0.924; peak 1.1 -> min 0.462/1.1 - 1 = -0.58
    assert E.max_drawdown(rp) == pytest.approx(0.462 / 1.1 - 1)
    # a loss on the first day counts against the starting wealth of 1
    assert E.max_drawdown(pd.Series([-0.1, 0.0])) == pytest.approx(-0.1)
    assert E.max_drawdown(pd.Series([0.01, 0.02])) == 0.0


def test_sortino_and_metrics_on_toy():
    ex = np.array([0.02, -0.01, 0.02, -0.01])
    dd = np.sqrt(np.mean(np.minimum(ex, 0) ** 2))
    assert E.sortino(ex) == pytest.approx(ex.mean() / dd * np.sqrt(252))
    rets = toy_rets(n=253, rm=0.001, rf=0.0)
    r = E.portfolio_returns(pd.Series(1.0, index=rets.index), rets)
    m = E.metrics(r)
    assert m["ann_return"] == pytest.approx(1.001**252 - 1)
    assert m["max_dd"] == 0.0
    assert m["n_switches"] == 0 and m["turnover_ann"] == 0.0
    # half in the market: beta 0.5, alpha 0 on a random market
    rng = np.random.default_rng(4)
    rets = rets.assign(rm=rng.normal(0.0005, 0.01, len(rets)), rf=0.0001)
    m = E.metrics(E.portfolio_returns(pd.Series(0.5, index=rets.index), rets))
    assert m["beta"] == pytest.approx(0.5)
    assert m["alpha_ann"] == pytest.approx(0.0, abs=1e-12)
    assert m["pct_in_market"] == 0.5


def test_newey_west_matches_ols_without_lags():
    rng = np.random.default_rng(1)
    x = rng.normal(size=500)
    y = 0.5 + 2 * x + rng.normal(size=500)
    b, se = E.ols_nw(y, x, lags=0)
    X = np.column_stack([np.ones_like(x), x])
    u = y - X @ b
    white = np.linalg.inv(X.T @ X) @ (X.T * u**2) @ X @ np.linalg.inv(X.T @ X)
    np.testing.assert_allclose(se, np.sqrt(np.diag(white)))
    assert b == pytest.approx([0.5, 2.0], abs=0.15)


# significance -------------------------------------------------------------------------------


def test_buy_and_hold_vs_itself_is_zero():
    rets = E.load_returns().loc[E.TEST[0]:E.TEST[1]]
    w = E.load_weights("buy_and_hold")
    ex = E.portfolio_returns(w, E.load_returns()).loc[E.TEST[0]:E.TEST[1], "ex"].to_numpy()
    jk = E.jk_memmel(ex, ex)
    assert jk["sr_diff_ann"] == 0.0 and jk["z"] == 0.0 and jk["p_two_sided"] == 1.0
    idx = E.stationary_indices(len(ex), 50, 20, np.random.default_rng(0))
    bs = E.bootstrap_sharpe_diff(ex, ex, idx)
    assert bs["sr_diff_ann"] == 0.0 and bs["ci95"] == [0.0, 0.0] and bs["p_two_sided"] == 1.0
    assert len(rets) == len(ex)


def test_jk_memmel_formula():
    rng = np.random.default_rng(2)
    a = rng.normal(0.0005, 0.01, 2000)
    b = 0.7 * a + rng.normal(0.0001, 0.007, 2000)
    s1, s2 = a.mean() / a.std(ddof=1), b.mean() / b.std(ddof=1)
    rho = np.corrcoef(a, b)[0, 1]
    V = (2 - 2 * rho + 0.5 * (s1**2 + s2**2 - 2 * s1 * s2 * rho**2)) / 2000
    assert E.jk_memmel(a, b)["z"] == pytest.approx((s1 - s2) / np.sqrt(V))


def test_stationary_bootstrap_blocks():
    idx = E.stationary_indices(1000, 200, 20, np.random.default_rng(3))
    assert idx.shape == (200, 1000) and idx.min() >= 0 and idx.max() < 1000
    breaks = (np.diff(idx, axis=1) != 1) & ~((idx[:, :-1] == 999) & (idx[:, 1:] == 0))
    assert 1 / breaks.mean() == pytest.approx(20, rel=0.1)


# crisis exclusion -------------------------------------------------------------------------


def test_force_market_covers_return_days():
    rets = toy_rets(n=10)
    w = pd.Series(0.0, index=rets.index)
    wf = E.force_market(w, str(rets.index[3].date()), str(rets.index[5].date()))
    r = E.portfolio_returns(wf, rets).loc[rets.index[3]:rets.index[5]]
    assert (r["w"] == 1.0).all()
    r_all = E.portfolio_returns(wf, rets)
    assert (r_all.drop(r.index)["w"] == 0.0).all()


# monthly path -------------------------------------------------------------------------------


@pytest.mark.parametrize("rule", ["binary", "linear"])
def test_monthly_weights_match_frozen_build_monthly(rule):
    """The committed monthly weights are T11's build_monthly on the authors' series with T8's frozen
    k (no re-tuning), and the weight changes only on the trading day after a month-end signal."""
    S = E.S
    choice = E.load_choice()
    params = {k: v for k, v in choice["chosen"][rule]["params"].items() if k != "W"}
    rets = S.load_returns()
    noise = S.load_noise()
    cal = rets.index[rets.index <= noise.index[-1] + pd.offsets.MonthEnd(0)]
    fresh = S.build_monthly(rule, params, noise, cal, S.MONTHLY_WINDOW)["w_market"].loc[:E.END]
    w = E.load_weights(f"{rule}_monthly")
    np.testing.assert_allclose(w.to_numpy(), fresh.to_numpy(), atol=1e-6)
    assert (w.index == fresh.index).all()
    # trades only on the first trading day of a month (the day after the month's last trading day)
    changed = w.index[w.diff().abs() > 1e-12]
    prev = pd.Series(w.index[:-1], index=w.index[1:]).reindex(changed)
    assert len(changed) > 0
    assert all(p.to_period("M") != d.to_period("M") for d, p in prev.items())


def test_monthly_strategy_in_evaluation():
    W = {s: E.load_weights(s) for s in ("buy_and_hold", "binary", "binary_monthly")}
    rets = E.load_returns()
    timing = E.crisis_timing(W | {"linear": W["binary"], "change": W["binary"],
                                  "linear_monthly": W["binary_monthly"]}, rets)
    # month-end samples miss the March 2020 spike; the weekly rule exits on 2020-03-05
    assert timing["covid_2020"]["spells"]["binary_monthly"] == []
    assert [sp["exit"] for sp in timing["covid_2020"]["spells"]["binary"]] == ["2020-03-05"]
    # 5 bp cost on the monthly rule equals 5 bp x total |dw|
    r0 = E.portfolio_returns(W["binary_monthly"], rets, 0)
    r5 = E.portfolio_returns(W["binary_monthly"], rets, 5)
    assert (r0["rp"] - r5["rp"]).sum() == pytest.approx(5e-4 * r0["trade"].sum())
