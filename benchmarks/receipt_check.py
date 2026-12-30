"""Whether a table of receipts is right: every receipt once, and nothing else."""
import re


def no_home_paths(text: str) -> str:
    """Take this PC's user folder out of results written as JSON, also where a listing cut the path short."""
    return re.sub(r'''[A-Za-z]:\\\\Users\\\\[^"\\]*(?:\\\\AppData(?:\\\\Local(?:\\\\Temp(?:\\\\[\w-]*)?)?)?)?''', "<home>", text)


def rows_right(text: str, receipts: list[tuple[str, str, str]], total: str) -> tuple[int, int]:
    """How many receipts have exactly one row, and how many rows too many there are.

    Looking only for each receipt accepted a table with one of them twice, and a wrong sum under it.
    """
    lines = [ln for ln in text.splitlines() if ln.strip(" ,;|")]
    rows = [ln for ln in lines[1:] if total not in ln.replace(",", "") and "total," not in ln.lower().replace(" ", "")[:8]]
    right = sum(1 for d, shop, amount in receipts if sum(d in ln and amount in ln and shop.split()[0] in ln for ln in rows) == 1)
    return right, max(0, len(rows) - len(receipts))
