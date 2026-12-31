"""A spreadsheet made from receipts or invoices is read again and compared with the files it came from.

The model that wrote it has no say here. Every receipt must be in the sheet exactly once, amounts are added in whole
cents, and a row no receipt accounts for is refused. A file that can't be read leaves the sheet unverified, never passed.
"""
from __future__ import annotations

import csv
import re
from collections import Counter
from pathlib import Path

_ABOUT = re.compile(r"\b(?:receipts|invoices|bills)\b", re.I)       # "make an invoice from my hours" reads no receipts
_MAKES = re.compile(r"\b(?:spread ?sheet|csv|table|ledger|excel)\b", re.I)
_TOTAL_LINE = re.compile(r"^\W*(?:grand total|total(?: due| paid)?|amount(?: due| paid)?)\b[^\d\n-]{0,12}(-?\d[\d,]*\.\d{2})\b", re.I | re.M)
_MONEY = re.compile(r"^[^\d-]{0,4}(-?\d[\d,]*(?:\.\d{1,2})?)[^\d]{0,4}$")
_TEXT, _PICTURES = (".txt", ".md", ".pdf", ".eml"), (".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff")
MAX_FILES = 300


def _cents(value: str) -> int | None:
    found = _MONEY.match(value.strip())
    return round(float(found[1].replace(",", "")) * 100) if found else None


def _words(cents: int) -> str:
    return f"{cents / 100:,.2f}"


def _text(path: Path) -> str:
    try:
        if path.suffix.lower() == ".pdf":
            from pypdf import PdfReader

            return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages[:20])
        return path.read_text(encoding="utf-8", errors="replace") if path.stat().st_size <= 200_000 else ""
    except Exception:  # a damaged PDF can raise almost anything
        return ""


def _sources(folders: list[Path]) -> tuple[list[tuple[str, int, str, str]], list[str]]:
    """(file name, amount in cents, first word of the first line, text) for each receipt, and the files that gave no amount."""
    read, unread = [], []
    files = [f for folder in folders for f in sorted(folder.rglob("*")) if f.is_file() and f.suffix.lower() in _TEXT + _PICTURES]
    for f in files[:MAX_FILES]:
        body = "" if f.suffix.lower() in _PICTURES else _text(f)
        totals = _TOTAL_LINE.findall(body)
        if not totals:
            unread.append(f.name)
            continue
        first = next((line.split()[0] for line in body.splitlines() if line.strip()), "")
        read.append((f.name, round(float(totals[-1].replace(",", "")) * 100), first.strip(",.:").lower(), " ".join(body.split()).lower()))
    return read, unread


def _rows(sheet: Path) -> tuple[list[tuple[int, str]], int | None]:
    """(amount, the row's text) for each row, and the figure in the total row if there is one."""
    with sheet.open(encoding="utf-8-sig", errors="replace", newline="") as f:
        table = [r for r in csv.reader(f) if any(c.strip() for c in r)]
    if not table:
        return [], None
    head = [c.strip().lower() for c in table[0]]
    column = next((i for i, c in enumerate(head) if re.search(r"amount|total|price|cost|sum", c)), None)
    body = table[1:] if column is not None or all(_cents(c) is None for c in table[0]) else table
    rows, total = [], None
    for row in body:
        cells = [row[column]] if column is not None and column < len(row) else list(reversed(row))
        amount = next((c for c in (_cents(x) for x in cells) if c is not None), None)
        if amount is None:
            continue
        if any(re.match(r"\s*(?:grand )?total\b", c, re.I) for c in row):
            total = amount
        else:
            rows.append((amount, " ".join(row).lower()))
    return rows, total


def check(request: str, folders: list[Path], since: float, also: tuple[Path, ...] = ()) -> tuple[bool, str] | None:
    """(verified, what to tell the user), or None when this was not a receipts spreadsheet written by this job."""
    if not (folders and _ABOUT.search(request or "") and _MAKES.search(request or "")):
        return None
    # The sheet may be saved beside the receipts or in the folder Pronto saves new files to (``also``).
    sheets = [f for folder in [*folders, *also] if folder.is_dir() for f in folder.rglob("*.csv") if f.stat().st_mtime >= since - 2]
    if not sheets:
        return None
    sheet = max(sheets, key=lambda f: f.stat().st_mtime)
    try:
        rows, total = _rows(sheet)
        receipts, unread = _sources(folders)
    except (OSError, csv.Error) as e:
        return False, f"**Not verified.** {sheet.name} could not be read back: {e}"
    if not receipts and not unread:
        return None
    wrong: list[str] = []
    left, counted = list(rows), set()
    for name, amount, shop, _body in receipts:
        match = next((r for r in left if r[0] == amount and shop in r[1]), None) or next((r for r in left if r[0] == amount and not re.search(r"[a-z]{3}", r[1])), None)
        if match:
            left.remove(match)
            counted.add(_body)
        elif _body not in counted:          # the same receipt saved twice may be in the sheet once
            wrong.append(f"{name} ({shop.title()}, {_words(amount)}) has no row of its own")
    wrong += [f"Extra row that no receipt accounts for: {_words(amount)}" for amount, _ in left]
    added = sum(a for a, _ in rows)
    if total is not None and total != added:
        wrong.append(f"The total says {_words(total)}, but the rows add up to {_words(added)}")
    if unread:
        wrong.append("No amount could be read from " + ", ".join(unread[:6]) + (f" and {len(unread) - 6} more" if len(unread) > 6 else "") + ", so check those yourself")
    twice = [body for body, n in Counter(r[3] for r in receipts).items() if n > 1]
    again = ["These look like the same receipt saved twice: " + ", ".join(r[0] for r in receipts if r[3] == body) for body in twice[:4]]
    if wrong:
        return False, f"**Not verified.** {sheet.name} does not match the receipts, so don't use it yet:\n" + "\n".join(f"- {w}" for w in (wrong + again)[:10])
    words = f"*Receipts checked: {len(receipts)} receipts, {len(rows)} rows, total {_words(added)} matches.*"
    return True, words + ("\n\n**Worth a look.** " + " ".join(again) if again else "")
