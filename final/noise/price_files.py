"""Find, read and check FedInvest "Securities Price" CSV files (T5).

Shared by build_series.py and fetch_reference.py. The engine (noise.py) has its own
reader for the canonical layout; this module only decides which files to run, and,
when a file is not in that layout, writes a canonical copy for the engine.

Canonical layout (assignment 5 files, FedInvest in 2026): no header, 8 columns
    CUSIP, security type, rate (decimal), maturity MM/DD/YYYY, call date, buy, sell, end-of-day
with types "MARKET BASED BILL|NOTE|BOND", "TIPS", "MARKET BASED FRN".

Assumptions for older or odd files (nothing here has been seen in a real file yet;
each is a guess that fails loudly rather than silently):
- A header row is allowed and skipped (first cell not a 9-character CUSIP).
- Extra trailing columns are ignored; fewer than 8 columns is a format error.
- Type labels are matched on words, case-insensitive: anything with TIPS, INFLATION or
  TIPS-like wording is TIPS; FRN or FLOATING is an FRN; otherwise BILL, NOTE or BOND
  map to MARKET BASED BILL/NOTE/BOND. Unknown labels are dropped and counted.
- Rates are decimals (0.04375). If every non-zero note/bond rate in a file is > 1,
  the file is taken to quote rates in percent and they are divided by 100.
- Maturity and call dates may be MM/DD/YYYY, M/D/YY or YYYY-MM-DD.
- Prices are per 100 face. Blank prices count as 0.
- A file is "unpublished" if no eligible bill/note/bond has an end-of-day price > 0
  (FedInvest posts buy/sell during the day and end-of-day later; an early download has
  only the former). It is "empty" if there are no eligible rows with any price > 0.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

FILE_RE = re.compile(r"securityprice_(\d{4}-\d{2}-\d{2})\.csv$", re.IGNORECASE)
CUSIP_RE = re.compile(r"^[0-9A-Z]{9}$")
ELIGIBLE = ("MARKET BASED BILL", "MARKET BASED NOTE", "MARKET BASED BOND")


def discover(folders) -> dict[str, Path]:
    """date -> file over the folders. On duplicates the earlier folder wins."""
    found: dict[str, Path] = {}
    for folder in map(Path, folders):
        if not folder.is_dir():
            continue
        for p in sorted(folder.iterdir()):
            m = FILE_RE.search(p.name)
            if m and m.group(1) not in found:
                try:
                    date.fromisoformat(m.group(1))
                except ValueError:
                    continue
                found[m.group(1)] = p
    return dict(sorted(found.items()))


def read_manifest(folders) -> dict[str, dict]:
    """date -> manifest row (date,rows,status,note) from manifest.csv in the folders."""
    out: dict[str, dict] = {}
    for folder in map(Path, folders):
        p = folder / "manifest.csv"
        if not p.exists():
            continue
        with p.open(newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                d = (row.get("date") or "").strip()
                if d and d not in out:
                    out[d] = {k: (v or "").strip() for k, v in row.items() if k}
    return out


def normalize_type(label: str) -> str | None:
    s = " ".join(label.upper().split())
    words = set(re.split(r"[^A-Z]+", s))
    if "TIPS" in words or "INFLATION" in words or "TIIS" in words:
        return "TIPS"
    if "FRN" in words or "FLOATING" in words:
        return "MARKET BASED FRN"
    for kind in ("BILL", "NOTE", "BOND"):
        if kind in words or kind + "S" in words:
            return f"MARKET BASED {kind}"
    return None


def parse_date(text: str) -> date | None:
    text = text.strip()
    if not text:
        return None
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"unrecognized date {text!r}")


def _num(text: str) -> float:
    text = text.strip().replace(",", "")
    return float(text) if text else 0.0


@dataclass
class FileCheck:
    path: Path
    status: str = "ok"            # ok | unpublished | empty | bad_format
    reason: str = ""
    rows: list = field(default_factory=list)   # canonical 8-tuples of strings
    canonical: bool = True        # the file is already in the canonical layout
    n_eligible: int = 0
    n_eod: int = 0
    unknown_types: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)


def check_file(path) -> FileCheck:
    """Read a FedInvest file defensively and say whether it can be used."""
    path = Path(path)
    fc = FileCheck(path)
    try:
        with path.open(newline="", encoding="utf-8-sig", errors="replace") as f:
            raw = [r for r in csv.reader(f) if any(c.strip() for c in r)]
    except OSError as e:
        fc.status, fc.reason = "bad_format", f"cannot read: {e}"
        return fc
    if not raw:
        fc.status, fc.reason = "empty", "file has no rows"
        return fc
    if not CUSIP_RE.match(raw[0][0].strip().upper()):
        fc.notes.append("header row skipped")
        fc.canonical = False
        raw = raw[1:]
    parsed = []
    for i, r in enumerate(raw, 1):
        if len(r) < 8:
            fc.status, fc.reason = "bad_format", f"row {i}: {len(r)} columns, expected 8"
            return fc
        if len(r) > 8:
            fc.canonical = False
        cusip, label, rate, mat, call, buy, sell, eod = (c.strip() for c in r[:8])
        kind = normalize_type(label)
        if kind is None:
            fc.unknown_types[label] = fc.unknown_types.get(label, 0) + 1
            fc.canonical = False
            continue
        if kind != label:
            fc.canonical = False
        try:
            m, c = parse_date(mat), parse_date(call)
            vals = (_num(rate), _num(buy), _num(sell), _num(eod))
        except ValueError as e:
            fc.status, fc.reason = "bad_format", f"row {i} ({cusip}): {e}"
            return fc
        if m is None:
            fc.status, fc.reason = "bad_format", f"row {i} ({cusip}): no maturity date"
            return fc
        if mat != m.strftime("%m/%d/%Y") or (c and call != c.strftime("%m/%d/%Y")):
            fc.canonical = False
        parsed.append([cusip.upper(), kind, vals[0], m, c, *vals[1:]])
    rates = [p[2] for p in parsed if p[1] in ELIGIBLE[1:] and p[2] > 0]
    if rates and min(rates) > 1:
        fc.notes.append("rates read as percent and divided by 100")
        fc.canonical = False
        for p in parsed:
            p[2] /= 100
    fc.rows = [(p[0], p[1], repr(p[2]), p[3].strftime("%m/%d/%Y"),
                p[4].strftime("%m/%d/%Y") if p[4] else "",
                f"{p[5]:.6f}", f"{p[6]:.6f}", f"{p[7]:.6f}") for p in parsed]
    elig = [p for p in parsed if p[1] in ELIGIBLE and not p[4]]
    fc.n_eligible = len(elig)
    fc.n_eod = sum(p[7] > 0 for p in elig)
    if fc.unknown_types:
        fc.notes.append("unknown types dropped: " + ", ".join(
            f"{k!r} x{v}" for k, v in sorted(fc.unknown_types.items())))
    if not elig or not any(max(p[5], p[6], p[7]) > 0 for p in elig):
        fc.status, fc.reason = "empty", "no non-callable bills, notes or bonds with a price > 0"
    elif fc.n_eod == 0:
        fc.status = "unpublished"
        fc.reason = (f"end-of-day = 0 for all {fc.n_eligible} bills, notes and bonds "
                     "(downloaded before FedInvest posted end-of-day prices)")
    return fc


def write_canonical(fc: FileCheck, out: Path) -> Path:
    with Path(out).open("w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(fc.rows)
    return Path(out)
