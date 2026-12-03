"""Tests for the monthly rule in final/backtest/strategy.py and the live run final/agent/daily_run.py (T11).

Run from the repo root:  uv run --with pytest pytest final/tests/test_daily_run.py
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from final.agent import daily_run as D
from final.backtest import strategy as S

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "final/agent/state.json"
AS_OF = "2026-12-02"


# ---------------------------------------------------------------------------- monthly rule, synthetic


def _obs(values, start="2020-01-01"):
    """One observation on the 15th and one on the 28th of each month; the 28th is the signal."""
    dates = []
    for m in pd.period_range(start, periods=len(values), freq="M"):
        dates += [m.start_time + pd.Timedelta(days=14), m.start_time + pd.Timedelta(days=27)]
    vals = np.repeat(values, 2).astype(float)
    vals[::2] = 99.0  # mid-month value must never be used
    return pd.Series(vals, index=pd.DatetimeIndex(dates))


def test_monthly_signal_is_last_obs_of_month():
    sig = S.monthly_signals(_obs(np.arange(40.0)), 36)
    assert (sig.index.day == 28).all()
    assert len(sig) == 40
    assert not (sig["noise_bp"] == 99.0).any()
    assert sig["z"].iloc[:35].isna().all() and sig["z"].iloc[35:].notna().all()
    window = sig["noise_bp"].iloc[4:40]
    assert sig["z"].iloc[-1] == pytest.approx((window.iloc[-1] - window.mean()) / window.std(ddof=1))


def test_monthly_boundary_z_equal_k_is_tbills():
    z = pd.Series([1.999, 2.0, 2.001, np.nan])
    assert S.target_from_z("binary", {"k": 2.0}, z).tolist()[:3] == [1.0, 0.0, 0.0]
    assert np.isnan(S.target_from_z("binary", {"k": 2.0}, z).iloc[3])


def test_monthly_trade_next_day_and_missing_month_holds():
    rng = np.random.default_rng(0)
    vals = rng.normal(1.0, 0.1, 40)
    vals[37] = 5.0  # spike -> T-bills
    obs = _obs(vals)
    obs = obs[obs.index.to_period("M") != pd.Period("2023-03", "M")]  # month 39 (index 38) missing
    cal = pd.bdate_range("2020-01-01", "2023-06-30")
    f = S.build_monthly("binary", {"k": 2.0}, obs, cal, 36)
    spike_sig = pd.Timestamp("2023-02-28")
    trade = cal[cal > spike_sig][0]
    assert f.loc[:spike_sig, "w_market"].eq(1.0).all()
    assert f.loc[trade, "w_market"] == 0.0
    # March is missing: nothing changes until April's signal is traded.
    april_trade = cal[cal > pd.Timestamp("2023-04-28")][0]
    assert f.loc[trade:april_trade - pd.Timedelta(days=1), "w_market"].eq(0.0).all()
    assert f.loc[april_trade, "w_market"] == 1.0


def test_monthly_no_lookahead():
    rng = np.random.default_rng(1)
    obs = _obs(rng.normal(1.0, 0.3, 60))
    cal = pd.bdate_range("2020-01-01", "2024-12-31")
    full = S.build_monthly("binary", {"k": 1.0}, obs, cal, 36)
    cut = pd.Timestamp("2023-07-10")
    part = S.build_monthly("binary", {"k": 1.0}, obs[obs.index <= cut], cal, 36)
    pd.testing.assert_series_equal(full["w_market"].loc[:cut], part["w_market"].loc[:cut])


def test_weekly_signal_uses_wednesday_samples_only():
    cal = pd.bdate_range("2020-01-01", "2023-12-29")
    rng = np.random.default_rng(2)
    obs = pd.Series(rng.normal(1.0, 0.1, len(cal)), index=cal)
    sig = S.weekly_signals(obs, cal, 151)
    assert (sig.index.weekday == 2).mean() > 0.95  # Wednesdays, or the prior day on a holiday
    assert sig["z"].iloc[:150].isna().all() and sig["z"].iloc[150:].notna().all()
    part = S.weekly_signals(obs[obs.index <= "2022-06-15"], cal, 151)
    pd.testing.assert_frame_equal(sig.loc[:part.index[-1]], part)  # no look-ahead
    f = S.build_monthly("binary", {"k": 2.0}, obs, cal, 151, sampling="weekly")
    assert f["w_market"].isin([0.0, 1.0]).all()


# ---------------------------------------------------------------------------- live run vs strategy.py


@pytest.fixture(scope="module")
def cfg():
    return D.load_config()


@pytest.fixture(scope="module")
def computed(cfg):
    return D.compute(cfg, log=lambda *a: None)


@pytest.fixture(scope="module")
def state(cfg):
    return D.build_state(cfg, AS_OF, log=lambda *a: None)


def test_weights_match_strategy_cli(computed, cfg, tmp_path):
    """strategy.py's monthly CLI, given the same spliced noise, gives the live run's weights."""
    obs = computed["obs"]
    if cfg["schedule"] == "weekly":
        ref = S.weekly_signals(obs, computed["rets"].index, cfg["window_weeks"])
        sig = computed["signals"]
        pd.testing.assert_frame_equal(sig[["noise_bp", "z"]], ref[["noise_bp", "z"]])
        return
    noise_csv = tmp_path / "spliced.csv"
    obs.rename("noise_bp").rename_axis("date").reset_index().to_csv(noise_csv, index=False)
    S.main(["--schedule", "monthly", "--noise", str(noise_csv), "--out", str(tmp_path)])
    ref = pd.read_csv(tmp_path / "weights_binary_monthly.csv", parse_dates=["date"]).set_index("date")
    live = computed["live"]
    common = live.index.intersection(ref.index)
    assert len(common) > 200
    np.testing.assert_array_equal(live.loc[common, "w_market"].to_numpy(), ref.loc[common, "w_market"].to_numpy())
    np.testing.assert_allclose(live.loc[common, "z"].to_numpy(), ref.loc[common, "z"].to_numpy(), atol=1e-6)


def test_pre_2026_signals_come_from_authors_only(computed, cfg):
    """Through 2025 the spliced monthly signal equals the authors-only one."""
    authors = S.load_noise(D.p(cfg["authors_csv"]))
    if cfg["schedule"] == "weekly":
        a = S.weekly_signals(authors, computed["rets"].index, cfg["window_weeks"])
    else:
        a = S.monthly_signals(authors, cfg["window_months"])
    s = computed["signals"]
    pre = s.index[s.index <= "2025-12-31"]
    pd.testing.assert_frame_equal(s.loc[pre, ["noise_bp", "z"]], a.loc[pre, ["noise_bp", "z"]])


def test_nav_recomputed_independently(state, cfg):
    """Rebuild weights from signal_history and NAV from returns.csv with a plain loop."""
    rets = pd.read_csv(ROOT / cfg["returns_csv"], index_col="date")
    dates = [r["date"] for r in state["nav"]]
    trades = {h["trade_date"]: h["w_target"] for h in state["signal_history"] if h["trade_date"]}
    w = trades.get(dates[0], state["signal_history"][0]["w_target"])
    c = cfg["cost_bp_per_unit_turnover"] / 1e4
    port = mkt = rf = float(cfg["inception"]["capital"])
    n_trades = 0
    for prev_d, d in zip(dates, dates[1:]):
        rm, rfr = rets.loc[d, "rm"], rets.loc[d, "rf"]
        port *= 1 + w * rm + (1 - w) * rfr
        mkt *= 1 + rm
        rf *= 1 + rfr
        new_w = trades.get(d, w)
        if new_w != w:
            port -= c * abs(new_w - w) * port
            n_trades += 1
        w = new_w
    last = state["nav"][-1]
    assert last["portfolio"] == pytest.approx(port, abs=0.02)
    assert last["market"] == pytest.approx(mkt, abs=0.02)
    assert last["rf"] == pytest.approx(rf, abs=0.02)
    assert w == state["w_market"]
    assert n_trades == len(state["trades"])


def test_state_contract(state):
    weekly = state["schedule"] == "weekly"
    unit, window = ("week", "window_weeks") if weekly else ("month", "window_months")
    assert state["strategy"] == "binary" and state["schedule"] in ("weekly", "monthly")
    assert state["rule"]["k"] == 2.0 and state["rule"][window] == (52 if weekly else 36)
    assert state["inception"] == {"date": "2026-01-02", "capital": 1000000}
    assert state["nav"][0] == {"date": "2026-01-02", "portfolio": 1e6, "market": 1e6, "rf": 1e6}
    assert state["data_date"] == state["nav"][-1]["date"]
    assert state["signal"]["date"] == state["signal_history"][-1]["date"]
    hist = [h["date"] for h in state["signal_history"]]
    assert hist == sorted(hist) and hist[0] < state["inception"]["date"]
    cov = state["data_coverage"]
    assert cov[unit + "s_with_file"] + cov[unit + "s_missing"] + cov[unit + "s_open"] == cov[unit + "s"]
    for m in cov["weekly" if weekly else "monthly"]:
        if m["status"] == "file":
            assert m["signal_date"] in hist


def test_committed_state_is_current(state):
    """The committed state.json is what the code produces from the committed inputs."""
    if not STATE.exists():
        pytest.skip("no state.json")
    committed = json.loads(STATE.read_text())
    committed["as_of"] = state["as_of"]
    assert committed == state


def test_second_run_is_noop(tmp_path):
    out = tmp_path / "state.json"
    args = ["--state", str(out), "--as-of", AS_OF]
    first = D.run(["--backfill", "2026-01-02", *args], log=lambda *a: None)
    assert first["changed"]
    before = out.read_bytes()
    second = D.run(args, log=lambda *a: None)
    assert not second["changed"] and second["added"] == 0 and second["restated"] == 0
    assert out.read_bytes() == before
