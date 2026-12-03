"""Fetch TreasuryDirect terms (and optionally coupon schedules) for CUSIPs in the price files.

OPTIONAL. The noise engine uses reference terms only for a note or bond in an odd first
coupon period (dated date, first coupon date) and to drop when-issued rows. On the 61
priced days Aug 24 - Nov 19, 2026 the series is identical with and without them (max
difference 0.0 bp, same N fit / N noise), so build_series.py runs fine without this
step. Run it when older files arrive if you want the reference schedules anyway.
Coupon schedules (`--schedules`) are not read by the engine at all; they are kept only
for parity with assignment 5's layout.

Adapted from assignment_5/scripts/fetch_history_reference.py and
fetch_reference_data.py (same file layout: additional_terms.json keyed by CUSIP with
the TreasuryDirect /securities/search rows, coupon_schedules.json keyed by CUSIP with
/secinterestpayments rows, sources.json with URL and time, an empty auctions.json), so
the output dir can be passed to compute_noise as one more reference dir.

Polite: each CUSIP is fetched once (cached in the output files, saved every 25), one
request at a time with a delay (default 0.5 s), and CUSIPs TreasuryDirect does not know
are remembered in not_found.json and not retried unless --retry-not-found.

    uv run python -m final.noise.fetch_reference --dry-run
    uv run python -m final.noise.fetch_reference            # terms only
    uv run python -m final.noise.fetch_reference --schedules
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

from final.noise import price_files
from final.noise.build_series import FEDINVEST_DIR, FINAL_REFERENCE, HISTORY_DIR
from final.noise.noise import DEFAULT_REFERENCE

TREASURY_API = "https://www.treasurydirect.gov/TA_WS"
COUPON_TYPES = ("MARKET BASED NOTE", "MARKET BASED BOND")


def get_json(url: str):
    """Copied from assignment_5/scripts/fetch_reference_data.py: curl uses the system
    certificate store on macOS."""
    result = subprocess.run(
        ["curl", "--silent", "--show-error", "--fail", "--location",
         "--globoff", "--retry", "2", "--max-time", "60", url],
        check=True, capture_output=True, text=True,
    )
    return json.loads(result.stdout)


def save_json(path: Path, value) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2) + "\n")
    tmp.replace(path)


def load(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def price_cusips(folders) -> set[str]:
    """Non-callable note and bond CUSIPs over every price file in the folders."""
    cusips = set()
    for path in price_files.discover(folders).values():
        fc = price_files.check_file(path)
        cusips.update(r[0] for r in fc.rows if r[1] in COUPON_TYPES and not r[4])
    return cusips


def known(reference_dirs) -> tuple[set[str], set[str]]:
    """(CUSIPs with terms, CUSIPs with schedules) in the reference dirs."""
    terms, scheds = set(), set()
    for d in map(Path, reference_dirs):
        terms |= {r["cusip"] for r in load(d / "auctions.json", [])}
        terms |= set(load(d / "additional_terms.json", {}))
        scheds |= set(load(d / "coupon_schedules.json", {}))
    return terms, scheds


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--folder", type=Path, action="append",
                    help="price folder, repeatable (default: fedinvest + assignment 5 history)")
    ap.add_argument("--reference-dir", type=Path, action="append",
                    help="known reference dirs (default: assignment 5's)")
    ap.add_argument("--output", type=Path, default=FINAL_REFERENCE)
    ap.add_argument("--schedules", action="store_true", help="also fetch coupon schedules")
    ap.add_argument("--delay", type=float, default=0.5, help="seconds between requests")
    ap.add_argument("--limit", type=int, default=None, help="at most this many requests")
    ap.add_argument("--retry-not-found", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="only count what is missing")
    args = ap.parse_args(argv)

    out = args.output
    folders = args.folder or [FEDINVEST_DIR, HISTORY_DIR]
    ref_dirs = [*(args.reference_dir or DEFAULT_REFERENCE), out]
    cusips = price_cusips(folders)
    have_terms, have_sched = known(ref_dirs)
    not_found = load(out / "not_found.json", {"terms": [], "schedules": []})
    skip_t = set() if args.retry_not_found else set(not_found["terms"])
    skip_s = set() if args.retry_not_found else set(not_found["schedules"])
    need_terms = sorted(cusips - have_terms - skip_t)
    need_sched = sorted(cusips - have_sched - skip_s) if args.schedules else []
    print(f"{len(cusips)} note/bond CUSIPs in the price files; missing terms: "
          f"{len(need_terms)}" + (f", missing schedules: {len(need_sched)}" if args.schedules
                                  else " (schedules not requested)"))
    if args.dry_run or not (need_terms or need_sched):
        return 0

    out.mkdir(parents=True, exist_ok=True)
    terms = load(out / "additional_terms.json", {})
    schedules = load(out / "coupon_schedules.json", {})
    sources = load(out / "sources.json", {})
    if not (out / "auctions.json").exists():
        save_json(out / "auctions.json", [])

    def flush():
        save_json(out / "additional_terms.json", terms)
        save_json(out / "sources.json", sources)
        save_json(out / "not_found.json", not_found)
        if args.schedules:
            save_json(out / "coupon_schedules.json", schedules)

    jobs = [("terms", c) for c in need_terms] + [("schedules", c) for c in need_sched]
    if args.limit is not None:
        jobs = jobs[:args.limit]
    errors = 0
    try:
        for k, (kind, cusip) in enumerate(jobs, 1):
            if kind == "terms":
                url = f"{TREASURY_API}/securities/search?" + urlencode(
                    {"format": "json", "cusip": cusip})
            else:
                url = f"{TREASURY_API}/secinterestpayments/{cusip}?format=json"
            try:
                rows = get_json(url)
            except (subprocess.CalledProcessError, json.JSONDecodeError) as e:
                errors += 1
                print(f"  {kind} {cusip}: request failed ({e}); will retry next run")
                rows = None
            if rows == [] or rows == {}:
                not_found[kind] = sorted(set(not_found[kind]) | {cusip})
            elif rows is not None:
                (terms if kind == "terms" else schedules)[cusip] = rows
                name = ("additional_terms_" if kind == "terms" else "schedule_") + cusip
                sources[name] = {"url": url,
                                 "retrieved_at": datetime.now(timezone.utc).isoformat()}
            if k % 25 == 0:
                flush()
                print(f"  {k}/{len(jobs)} requests")
            time.sleep(args.delay)
    finally:
        flush()
    print(f"saved to {out}; not found: {len(not_found['terms'])} terms, "
          f"{len(not_found['schedules'])} schedules; request errors: {errors}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
