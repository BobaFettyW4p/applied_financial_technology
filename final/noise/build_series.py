"""Daily noise series from FedInvest price files (T5).

Scans the price folders (default: final/data/raw/fedinvest/ then assignment 5's
history; on a date in both, the first folder wins), runs compute_noise on every day
in parallel, caches each day as noise_days/noise_day_YYYY-MM-DD.json, and writes the
series (PLAN.md contract) plus a failure log.

A cached day is reused when its source file (sha256), price field and reference mode
are unchanged; --force recomputes everything. Failed or skipped days are not cached,
so they are retried on every run (the checks are cheap).

    uv run python -m final.noise.build_series            # incremental
    uv run python -m final.noise.build_series --force    # recompute all days
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import sys
import tempfile
import time
import traceback
from multiprocessing import get_context
from pathlib import Path

from final.noise import price_files
from final.noise.noise import DEFAULT_REFERENCE, ROOT, compute_noise

FEDINVEST_DIR = ROOT / "final" / "data" / "raw" / "fedinvest"
HISTORY_DIR = ROOT / "assignment_5" / "data" / "raw" / "history"
PROCESSED = ROOT / "final" / "data" / "processed"
FINAL_REFERENCE = ROOT / "final" / "data" / "reference"
REFERENCE_DIRS = [*DEFAULT_REFERENCE, FINAL_REFERENCE]

SERIES_COLUMNS = ["date", "noise_bp", "n_fit", "n_noise", "n_filtered",
                  "b0", "b1", "b2", "b3", "tau1", "tau2", "price_field"]
FAILURE_COLUMNS = ["date", "file", "status", "reason"]


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def cache_path(cache_dir: Path, day: str) -> Path:
    return Path(cache_dir) / f"noise_day_{day}.json"


def _cache_valid(path: Path, digest: str, price_field: str, use_reference: bool,
                 allow_unpublished: bool = False) -> dict | None:
    if not path.exists():
        return None
    try:
        res = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    b = res.get("build", {})
    if (b.get("source_sha256") == digest and res.get("price_field") == price_field
            and b.get("reference") == use_reference
            and (b.get("file_status") == "ok" or allow_unpublished)):
        return res
    return None


def run_day(job: dict) -> dict:
    """Worker: check one file, compute the noise and write the day JSON.
    Returns {'date', 'ok', 'status', 'reason', 'elapsed_s'} (no exceptions escape)."""
    day, path = job["date"], Path(job["file"])
    t0 = time.perf_counter()
    out = {"date": day, "file": _rel(path), "ok": False, "status": "error", "reason": ""}
    try:
        fc = price_files.check_file(path)
        if fc.status != "ok" and not (fc.status == "unpublished" and job["allow_unpublished"]):
            out.update(status=fc.status, reason=fc.reason)
            return out
        refs = [str(d) for d in job["reference_dirs"]] if job["use_reference"] else None
        if fc.canonical:
            res = compute_noise(path, day, refs, price_field=job["price_field"])
        else:
            with tempfile.TemporaryDirectory() as tmp:
                canon = price_files.write_canonical(fc, Path(tmp) / path.name)
                res = compute_noise(canon, day, refs, price_field=job["price_field"])
        if not (isinstance(res.get("noise_bp"), (int, float)) and math.isfinite(res["noise_bp"])):
            out.update(status="error", reason=f"noise is not finite (n_noise={res.get('n_noise')})")
            return out
        elapsed = time.perf_counter() - t0
        res["source_file"] = _rel(path)
        res["build"] = {
            "source_sha256": job["sha256"], "reference": job["use_reference"],
            "reference_dirs": [_rel(d) for d in job["reference_dirs"]] if refs else [],
            "file_status": fc.status, "file_notes": fc.notes,
            "normalized": not fc.canonical, "elapsed_s": round(elapsed, 3),
        }
        dest = Path(job["cache"])
        tmp_dest = dest.with_suffix(".json.tmp")
        tmp_dest.write_text(json.dumps(res, separators=(",", ":")) + "\n")
        tmp_dest.replace(dest)
        out.update(ok=True, status="ok", elapsed_s=elapsed)
    except Exception as e:  # noqa: BLE001 - a bad day must not stop the run
        out.update(status="error", reason=f"{type(e).__name__}: {e}".replace("\n", " "),
                   trace=traceback.format_exc())
    out.setdefault("elapsed_s", time.perf_counter() - t0)
    return out


def _rel(p) -> str:
    p = Path(p)
    try:
        return str(p.resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


def series_row(res: dict) -> dict:
    p = res["params"]
    return {"date": res["date"], "noise_bp": res["noise_bp"], "n_fit": res["n_fit"],
            "n_noise": res["n_noise"], "n_filtered": res["n_filtered"],
            **{k: p[k] for k in ("b0", "b1", "b2", "b3", "tau1", "tau2")},
            "price_field": res["price_field"]}


def coverage(days) -> dict:
    """Coverage by calendar month (files may be daily, monthly or sparse; nothing here
    assumes consecutive business days)."""
    days = sorted(days)
    if not days:
        return {"first": None, "last": None, "n_days": 0, "n_months": 0,
                "months_without_data": 0}
    months = sorted({d[:7] for d in days})
    y0, m0 = map(int, months[0].split("-"))
    y1, m1 = map(int, months[-1].split("-"))
    span = (y1 - y0) * 12 + (m1 - m0) + 1
    return {"first": days[0], "last": days[-1], "n_days": len(days),
            "n_months": len(months), "months_without_data": span - len(months)}


def build(folders=(FEDINVEST_DIR, HISTORY_DIR), cache_dir=PROCESSED / "noise_days",
          out_csv=PROCESSED / "noise_fedinvest.csv",
          failures_csv=PROCESSED / "noise_fedinvest_failures.csv",
          reference_dirs=REFERENCE_DIRS, use_reference=True, price_field="mid",
          force=False, workers=None, allow_unpublished=False, start=None, end=None,
          log=print) -> dict:
    """Run the pipeline. Returns a summary dict (also used by the tests)."""
    cache_dir, out_csv, failures_csv = Path(cache_dir), Path(out_csv), Path(failures_csv)
    cache_dir.mkdir(parents=True, exist_ok=True)
    files = price_files.discover(folders)
    manifest = price_files.read_manifest(folders)
    if start:
        files = {d: p for d, p in files.items() if d >= start}
    if end:
        files = {d: p for d, p in files.items() if d <= end}
    reference_dirs = [Path(d) for d in reference_dirs if Path(d).is_dir()]

    results: dict[str, dict] = {}
    failures: list[dict] = []
    jobs = []
    for day, path in files.items():
        digest = sha256(path)
        cp = cache_path(cache_dir, day)
        cached = None if force else _cache_valid(cp, digest, price_field, use_reference,
                                                allow_unpublished)
        if cached is not None:
            results[day] = cached
            continue
        jobs.append({"date": day, "file": str(path), "sha256": digest, "cache": str(cp),
                     "price_field": price_field, "use_reference": use_reference,
                     "reference_dirs": [str(d) for d in reference_dirs],
                     "allow_unpublished": allow_unpublished})

    # Manifest rows that say a file should exist but it does not.
    for day, row in manifest.items():
        if (start and day < start) or (end and day > end) or day in files:
            continue
        if row.get("status", "").lower() == "ok":
            failures.append({"date": day, "file": "", "status": "missing",
                             "reason": "manifest status=ok but no file found"})

    log(f"{len(files)} price files ({len(results)} cached, {len(jobs)} to compute)")
    t0 = time.perf_counter()
    times = []
    if jobs:
        n = workers or max(1, min(len(jobs), (os.cpu_count() or 2) - 1))
        if n == 1:
            outcomes = map(run_day, jobs)
            pool = None
        else:
            pool = get_context("spawn").Pool(n)
            outcomes = pool.imap_unordered(run_day, jobs)
        try:
            for k, o in enumerate(outcomes, 1):
                if o["ok"]:
                    results[o["date"]] = json.loads(cache_path(cache_dir, o["date"]).read_text())
                    times.append(o["elapsed_s"])
                else:
                    failures.append({c: o.get(c, "") for c in FAILURE_COLUMNS})
                    if o.get("trace"):
                        log(o["trace"])
                if k % 50 == 0 or k == len(jobs):
                    log(f"  {k}/{len(jobs)} days done ({time.perf_counter() - t0:.1f} s)")
        finally:
            if pool is not None:
                pool.close()
                pool.join()
    wall = time.perf_counter() - t0

    # A day that failed now must not keep a stale cached result in the series.
    failed = {f["date"] for f in failures}
    rows = [series_row(results[d]) for d in sorted(results) if d not in failed]
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="") as f:
        w = csv.DictWriter(f, SERIES_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    failures.sort(key=lambda r: r["date"])
    with failures_csv.open("w", newline="") as f:
        w = csv.DictWriter(f, FAILURE_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(failures)
    cov = coverage([r["date"] for r in rows])
    log(f"coverage: {cov['n_days']} days in {cov['n_months']} calendar months, "
        f"{cov['first']} to {cov['last']}; months in that span with no day: "
        f"{cov['months_without_data']}")
    summary = {"coverage": cov, "n_files": len(files), "n_cached": len(files) - len(jobs),
               "n_computed": len(times), "n_failed": len(failures), "n_series": len(rows),
               "wall_s": wall, "cpu_s_per_day": (sum(times) / len(times)) if times else None}
    log(f"series: {len(rows)} days -> {_rel(out_csv)}; failures: {len(failures)} -> "
        f"{_rel(failures_csv)}")
    if times:
        log(f"computed {len(times)} days in {wall:.1f} s wall "
            f"({wall / len(jobs):.2f} s/day wall, {summary['cpu_s_per_day']:.2f} s/day per worker)")
    for f in failures:
        log(f"  failed {f['date']}: {f['status']}: {f['reason']}")
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the FedInvest noise series (T5).")
    ap.add_argument("--folder", type=Path, action="append",
                    help="price folder, repeatable, in priority order "
                         "(default: final/data/raw/fedinvest, assignment_5/data/raw/history)")
    ap.add_argument("--cache-dir", type=Path, default=PROCESSED / "noise_days")
    ap.add_argument("--out", type=Path, default=PROCESSED / "noise_fedinvest.csv")
    ap.add_argument("--failures", type=Path, default=PROCESSED / "noise_fedinvest_failures.csv")
    ap.add_argument("--reference-dir", type=Path, action="append",
                    help="reference terms dir, repeatable (default: assignment 5's and "
                         "final/data/reference)")
    ap.add_argument("--no-reference", action="store_true",
                    help="build every coupon schedule from the maturity date alone")
    ap.add_argument("--price-field", default="mid",
                    choices=["mid", "buy", "sell", "end_of_day"])
    ap.add_argument("--force", action="store_true", help="recompute cached days")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--allow-unpublished", action="store_true",
                    help="also run files with no end-of-day prices (buy/sell mid only)")
    ap.add_argument("--start", help="first date, YYYY-MM-DD")
    ap.add_argument("--end", help="last date, YYYY-MM-DD")
    args = ap.parse_args(argv)
    summary = build(folders=args.folder or (FEDINVEST_DIR, HISTORY_DIR),
                    cache_dir=args.cache_dir, out_csv=args.out, failures_csv=args.failures,
                    reference_dirs=args.reference_dir or REFERENCE_DIRS,
                    use_reference=not args.no_reference, price_field=args.price_field,
                    force=args.force, workers=args.workers,
                    allow_unpublished=args.allow_unpublished, start=args.start, end=args.end)
    return 0 if summary["n_series"] else 1


if __name__ == "__main__":
    sys.exit(main())
