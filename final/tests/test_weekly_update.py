"""Tests for the pure parts of final/agent/weekly_update.py."""
from datetime import date

from final.agent import weekly_update as W


def test_latest_wednesday():
    assert W.latest_wednesday(date(2026, 12, 2)) == date(2026, 12, 2)  # Wednesday
    assert W.latest_wednesday(date(2026, 12, 3)) == date(2026, 12, 2)
    assert W.latest_wednesday(date(2026, 12, 7)) == date(2026, 12, 2)  # Monday
    assert W.latest_wednesday(date(2026, 12, 8)) == date(2026, 12, 2)  # Tuesday
    assert W.latest_wednesday(date(2026, 12, 9)) == date(2026, 12, 9)


def test_published_share():
    row = "912797VA2,MARKET BASED BILL,0.0,12/03/2027,,0.0,99.98,{}"
    assert W.published_share("\n".join(row.format("0.000000") for _ in range(4))) == 0.0
    assert W.published_share("\n".join(row.format("99.99") for _ in range(4))) == 1.0
    assert W.published_share("") == 0.0
    mixed = "\n".join([row.format("99.99"), row.format("0")])
    assert W.published_share(mixed) == 0.5


def _state(history, as_of_sig):
    return {"signal": as_of_sig, "signal_history": history,
            "performance": {"portfolio_return": 0.05, "market_return": 0.06, "rf_return": 0.03},
            "inception": {"date": "2026-01-02"}}


def test_new_signal_crossing_and_summary():
    h = [{"date": "2026-03-18", "w_target": 1.0}, {"date": "2026-03-25", "w_target": 0.0}]
    sig = {"date": "2026-03-25", "noise_bp": 2.09, "z": 2.2, "threshold": 2.0, "w_target": 0.0}
    old = {"signal": {"date": "2026-03-18"}}
    out = W.new_signal(old, _state(h, sig))
    assert out["is_new"] and out["crossed"] and out["prev_w_target"] == 1.0
    text = W.summary(out, _state(h, sig), "fetched x")
    assert "ALERT" in text and "T-bills" in text
    same = W.new_signal({"signal": {"date": "2026-03-25"}}, _state(h, sig))
    assert not same["is_new"]
    h2 = [{"date": "2026-03-18", "w_target": 1.0}, {"date": "2026-03-25", "w_target": 1.0}]
    sig2 = dict(sig, w_target=1.0, z=0.3)
    assert not W.new_signal(old, _state(h2, sig2))["crossed"]
    assert "ALERT" not in W.summary(W.new_signal(old, _state(h2, sig2)), _state(h2, sig2), "x")
