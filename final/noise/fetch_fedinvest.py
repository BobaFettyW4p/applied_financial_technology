"""Download FedInvest "Securities Price" CSVs by script (T4/T5 helper).

The FedInvest historical-price page is a plain three-step form flow (no JavaScript):
  1. GET  selectSecurityPriceDate          -> session cookie + CSRF token
  2. POST selectSecurityPriceDate          (priceDate=YYYY-MM-DD) -> 302 to securityPriceDetail
  3. GET  securityPriceDetail              -> HTML table headed "Prices For: <Month D, YYYY>"
  4. POST securityPriceDetail              (priceDateDay/Month/Year, fileType=csv) -> the CSV
Each file is accepted only if the page header's date equals the requested date, so a wrong-date
file can never be saved under a right-date name.

Output matches T4: `securityprice_YYYY-MM-DD.csv` (headerless, 8 columns) plus a row appended to
`manifest.csv` (date,rows,status,note). Dates already in the manifest or on disk are skipped, so
the script resumes where it stopped. Status is `ok`, `holiday` (US federal holiday), `empty` (page
shows no prices) or `error`; only `ok` writes a file.

Politeness: one request at a time, DELAY seconds between dates (default 2). On HTTP 403/429/503 or
a CAPTCHA-looking page the script stops and says so; it does not retry around a block.

Run from the repo root:
    uv run python -m final.noise.fetch_fedinvest --start 2008-05-30 --end 2026-12-01 --every-business-day
    uv run python -m final.noise.fetch_fedinvest --start 2026-01-02 --end 2026-07-31
    uv run python -m final.noise.fetch_fedinvest --start 2008-05-30 --end 2026-12-01 --weekday 2   # Wednesdays
    uv run python -m final.noise.fetch_fedinvest --dates 2025-12-31 --out /some/scratch/dir --force   # test
By default (no --every-business-day) it fetches month-ends only, like the existing monthly sample.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "final/data/raw/fedinvest"
BASE = "https://www.treasurydirect.gov/GA-FI/FedInvest"
SELECT = f"{BASE}/selectSecurityPriceDate"
DETAIL = f"{BASE}/securityPriceDetail"
UA = "Mozilla/5.0 (research script; course project, contact via GitHub repo)"
CSRF_RE = re.compile(r'name="_csrf"\s+value="([^"]+)"')
HEAD_RE = re.compile(r"Prices For:\s*([A-Za-z]+ \d{1,2}, \d{4})")
CUSIP_RE = re.compile(r"^[0-9A-Z]{9}$")


class Blocked(RuntimeError):
    """The site refused us (rate limit / CAPTCHA). Stop, don't work around it."""


# ---------------------------------------------------------------------------- calendar


def federal_holidays(year: int) -> set[date]:
    """US federal holidays (observed), enough to label expected no-data days."""
    def nth(month, weekday, n):
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))
        return d

    def last(month, weekday):
        d = date(year, month + 1, 1) - timedelta(days=1) if month < 12 else date(year, 12, 31)
        return d - timedelta(days=(d.weekday() - weekday) % 7)

    fixed = [date(year, 1, 1), date(year, 6, 19), date(year, 7, 4), date(year, 11, 11), date(year, 12, 25)]
    obs = set()
    for d in fixed:
        obs.add(d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d)
    obs |= {nth(1, 0, 3), nth(2, 0, 3), last(5, 0), nth(9, 0, 1), nth(10, 0, 2), nth(11, 3, 4)}
    return obs


def candidate_dates(start: date, end: date, every_day: bool, weekday: int | None = None) -> list[date]:
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    days = [d for d in days if d.weekday() < 5]
    if weekday is not None:  # e.g. 2 = every Wednesday (the backtest's signal day)
        return [d for d in days if d.weekday() == weekday]
    if every_day:
        return days
    last_in_month: dict[tuple[int, int], date] = {}
    for d in days:
        last_in_month[(d.year, d.month)] = d
    return sorted(last_in_month.values())


# ---------------------------------------------------------------------------- manifest


def read_manifest(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    with path.open(newline="") as f:
        return {r["date"]: r for r in csv.DictReader(f)}


def append_manifest(path: Path, d: date, rows: int, status: str, note: str) -> None:
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["date", "rows", "status", "note"])
        w.writerow([d.isoformat(), rows, status, note])


# ---------------------------------------------------------------------------- fetching


def _check(resp: requests.Response) -> requests.Response:
    if resp.status_code in (403, 429, 503) or "captcha" in resp.text[:5000].lower():
        raise Blocked(f"HTTP {resp.status_code} from {resp.url}")
    resp.raise_for_status()
    return resp


def fetch_day(s: requests.Session, d: date) -> tuple[str, str | None, str]:
    """Return (status, csv_text or None, note) for price date d."""
    r = _check(s.get(SELECT, timeout=30))
    m = CSRF_RE.search(r.text)
    if not m:
        return "error", None, "no CSRF token on the form page"
    r = _check(s.post(SELECT, data={"_csrf": m.group(1), "priceDate": d.isoformat(), "submit": "Show Prices"},
                      timeout=30, allow_redirects=True))
    page = r.text
    head = HEAD_RE.search(page)
    if not head:
        msg = re.search(r'class="errormessage">\s*<p>(.*?)</p>', page, re.S)
        return "empty", None, (msg.group(1).strip() if msg else "no 'Prices For' header")[:120]
    shown = datetime.strptime(head.group(1), "%B %d, %Y").date()
    if shown != d:
        return "error", None, f"page shows {shown}, wanted {d}"
    csrf = CSRF_RE.search(page)
    form = {"priceDateDay": str(d.day), "priceDateMonth": str(d.month), "priceDateYear": str(d.year),
            "fileType": "csv", "csv": "CSV FORMAT"}
    if csrf:
        form["_csrf"] = csrf.group(1)
    r = _check(s.post(DETAIL, data=form, timeout=60))
    return "ok", r.text, ""


def validate_csv(text: str, d: date) -> tuple[int, str]:
    """(n_rows, problem). Headerless, >= 8 columns, valid CUSIPs, nothing matured on/before d."""
    rows = [r for r in csv.reader(text.replace("\r", "").splitlines()) if r]
    if not rows:
        return 0, "empty file"
    if "<html" in text[:500].lower():
        return 0, "got an HTML page instead of a CSV"
    for r in rows:
        if len(r) < 8 or not CUSIP_RE.match(r[0].strip()):
            return len(rows), f"bad row {r[:3]}"
        if r[3].strip():
            try:
                mat = datetime.strptime(r[3].strip(), "%m/%d/%Y").date()
            except ValueError:
                return len(rows), f"bad maturity {r[3]!r}"
            if mat <= d:
                return len(rows), f"maturity {mat} on/before price date"
    return len(rows), ""


def run(dates: list[date], out: Path, delay: float, force: bool) -> dict[str, int]:
    out.mkdir(parents=True, exist_ok=True)
    manifest_path = out / "manifest.csv"
    seen = read_manifest(manifest_path)
    counts = {"ok": 0, "skipped": 0, "holiday": 0, "empty": 0, "error": 0}
    s = requests.Session()
    s.headers["User-Agent"] = UA
    todo = []
    for d in dates:
        f = out / f"securityprice_{d.isoformat()}.csv"
        done = f.exists() or d.isoformat() in seen
        if done and not force:
            counts["skipped"] += 1
        else:
            todo.append(d)
    print(f"{len(todo)} to fetch, {counts['skipped']} already done", flush=True)
    for i, d in enumerate(todo, 1):
        try:
            status, text, note = fetch_day(s, d)
        except Blocked as e:
            print(f"STOPPED: {e}. Not retrying; wait and rerun to resume.", file=sys.stderr)
            break
        except requests.RequestException as e:
            status, text, note = "error", None, f"{type(e).__name__}: {e}"[:120]
        rows = 0
        if status == "ok":
            rows, problem = validate_csv(text, d)
            if problem == "empty file":
                status, note = "empty", "page loads but the CSV has no rows"
            elif problem:
                status, note = "error", problem
        if status == "empty" and d in federal_holidays(d.year):
            status, note = "holiday", "US federal holiday"
        if status == "ok":
            tmp = out / f".securityprice_{d.isoformat()}.csv.tmp"
            tmp.write_text(text.replace("\r\n", "\n") if "\r\n" in text else text)
            tmp.replace(out / f"securityprice_{d.isoformat()}.csv")
        if not (status == "error" and force is False and note.startswith(("ConnectionError", "Timeout"))):
            append_manifest(manifest_path, d, rows, status, note)  # transient network errors stay retryable
        counts[status] += 1
        print(f"[{i}/{len(todo)}] {d} {status} {rows or ''} {note}", flush=True)
        time.sleep(delay)
    return counts


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", type=date.fromisoformat, default=date(2008, 5, 30))
    ap.add_argument("--end", type=date.fromisoformat, default=date.today() - timedelta(days=1))
    ap.add_argument("--dates", nargs="*", type=date.fromisoformat, help="explicit dates (overrides start/end)")
    ap.add_argument("--every-business-day", action="store_true", help="every weekday, not just month-ends")
    ap.add_argument("--weekday", type=int, choices=range(5), help="only this weekday (0=Mon .. 4=Fri); 2 = Wednesdays")
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    ap.add_argument("--delay", type=float, default=2.0, help="seconds between dates")
    ap.add_argument("--force", action="store_true", help="refetch even if already in the manifest / on disk")
    args = ap.parse_args(argv)
    dates = sorted(args.dates) if args.dates else candidate_dates(args.start, args.end, args.every_business_day, args.weekday)
    print(run(dates, args.out, args.delay, args.force))


if __name__ == "__main__":
    main()
