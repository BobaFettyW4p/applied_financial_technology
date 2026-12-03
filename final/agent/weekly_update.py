"""Weekly update of the live portfolio (extension; run by .github/workflows/final-weekly.yml).

1. Fetch the latest Wednesday's FedInvest file into a scratch dir. It is used only if end-of-day prices are
   published (FedInvest posts them some hours after the close; a file with end-of-day = 0 is not committed).
2. Copy it into final/data/raw/fedinvest/ (+ manifest row), then rebuild the live state with daily_run.
3. Write a summary for the PR body and, if the target weight changed at the newest signal, an alert flag.

    uv run python final/agent/weekly_update.py                 # latest Wednesday on or before today
    uv run python final/agent/weekly_update.py --date 2026-12-02 --summary /tmp/s.md

Exit status 0 in every expected case, including "nothing new" (the summary file says so and `changed=false` is
written to $GITHUB_OUTPUT). A blocked or failing download exits non-zero so the workflow shows red.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from final.agent import daily_run  # noqa: E402
from final.noise import fetch_fedinvest as F  # noqa: E402

STATE = ROOT / "final/agent/state.json"
RAW = F.OUT_DIR
MIN_PUBLISHED = 0.5  # share of rows with end-of-day > 0 for the file to count as published


def latest_wednesday(today: date) -> date:
    """The most recent Wednesday on or before `today`."""
    return today - timedelta(days=(today.weekday() - 2) % 7)


def published_share(text: str) -> float:
    """Share of rows whose end-of-day price (8th column) is above zero."""
    rows = [r for r in csv.reader(text.splitlines()) if len(r) >= 8]
    if not rows:
        return 0.0
    return sum(1 for r in rows if _num(r[7]) > 0) / len(rows)


def _num(x: str) -> float:
    try:
        return float(x)
    except ValueError:
        return 0.0


def fetch_wednesday(d: date, delay: float = 0.0) -> tuple[str, str]:
    """(status, message). status: new | have | unpublished | holiday | empty | error."""
    target = RAW / f"securityprice_{d.isoformat()}.csv"
    if target.exists() and published_share(target.read_text()) >= MIN_PUBLISHED:
        return "have", f"{target.name} already present and published"
    with tempfile.TemporaryDirectory() as tmp:
        counts = F.run([d], Path(tmp), delay, force=True)
        got = Path(tmp) / target.name
        if got.exists():
            share = published_share(got.read_text())
            if share < MIN_PUBLISHED:
                return "unpublished", f"{d}: end-of-day prices not posted yet ({share:.0%} of rows); try again later"
            shutil.copyfile(got, target)
            rows = sum(1 for _ in csv.reader(got.read_text().splitlines()))
            F.append_manifest(RAW / "manifest.csv", d, rows, "ok", "weekly update")
            return "new", f"fetched {target.name} ({rows} rows)"
        status = next((k for k in ("holiday", "empty") if counts.get(k)), "error")
        if status == "error":
            return "error", f"{d}: download failed ({counts})"
        return status, f"{d}: no FedInvest data ({status})"


def new_signal(old: dict | None, new: dict) -> dict:
    """What the newest signal did compared with the previous state's. Pure function of two states."""
    sig = new["signal"]
    hist = new["signal_history"]
    prev = hist[-2] if len(hist) >= 2 else None
    old_date = old["signal"]["date"] if old else None
    return {
        "date": sig["date"], "noise_bp": sig["noise_bp"], "z": sig["z"], "k": sig["threshold"],
        "w_target": sig["w_target"], "prev_w_target": prev["w_target"] if prev else None,
        "is_new": sig["date"] != old_date,
        "crossed": bool(prev) and prev["w_target"] != sig["w_target"],
    }


def summary(sig: dict, state: dict, fetch_msg: str) -> str:
    perf = state["performance"]
    side = "T-bills" if sig["w_target"] == 0 else "the stock market"
    lines = [f"## Weekly update: signal {sig['date']}", "", f"- Data: {fetch_msg}",
             f"- Noise {sig['noise_bp']:.2f} bp, z = {sig['z']:.2f} (threshold k = {sig['k']:.1f}): the rule targets {side}.",
             f"- Portfolio {perf['portfolio_return']:+.2%} vs market {perf['market_return']:+.2%} "
             f"vs T-bills {perf['rf_return']:+.2%} since {state['inception']['date']}."]
    if sig["crossed"]:
        lines.append(f"- **ALERT: the target weight changed** (was w_market = {sig['prev_w_target']:.0f}, now {sig['w_target']:.0f}).")
    return "\n".join(lines) + "\n"


def set_output(key: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            f.write(f"{key}={value}\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", type=date.fromisoformat, default=latest_wednesday(date.today()))
    ap.add_argument("--summary", type=Path, default=Path("weekly_summary.md"))
    ap.add_argument("--as-of", default=date.today().isoformat())
    args = ap.parse_args(argv)

    old = json.loads(STATE.read_text()) if STATE.exists() else None
    status, msg = fetch_wednesday(args.date)
    print(f"{status}: {msg}")
    if status == "error":
        return 1
    if status in ("unpublished", "holiday", "empty"):
        args.summary.write_text(f"## Weekly update: nothing new\n\n- {msg}\n")
        set_output("changed", "false")
        set_output("alert", "false")
        return 0

    inception = json.loads(daily_run.CONFIG.read_text())["inception"]["date"]
    res = daily_run.run(["--backfill", inception, "--as-of", args.as_of])
    state = res["state"]
    sig = new_signal(old, state)
    args.summary.write_text(summary(sig, state, msg))
    changed = status == "new" or res["changed"]
    set_output("changed", "true" if changed else "false")
    set_output("alert", "true" if sig["is_new"] and sig["crossed"] else "false")
    set_output("signal_date", sig["date"])
    print(args.summary.read_text())
    return 0


if __name__ == "__main__":
    sys.exit(main())
