"""What Pronto did and what it refused, in a log that shows when somebody changed it.

Each line of ``data/audit.jsonl`` carries an HMAC over itself and the line before, made with a key that Windows keeps closed. Changing,
removing or adding a line breaks the chain from there on. ``audit.head`` holds the number of lines and the last HMAC, encrypted, so
lines cut off at the end show too. Arguments are never written here, only a digest of them: the readable copy is in the encrypted
``safety.db``.

It proves a change to whoever reads the log, and prevents none. A program that runs under the user's account could ask Windows for the
key and forge a whole new log.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

from openpronto.config import DATA_DIR
from openpronto.safety import sealed

log = logging.getLogger("jarvis.audit")
FILE = DATA_DIR / "audit.jsonl"
START = "0" * 64
_lock = threading.RLock()


def _mac(folder: Path, before: str, row: dict) -> str:
    key = hmac.new(sealed.key(folder), b"pronto audit log", hashlib.sha256).digest()
    return hmac.new(key, (before + json.dumps(row, sort_keys=True, ensure_ascii=False)).encode("utf-8"), hashlib.sha256).hexdigest()


def _head_of(path: Path) -> Path:
    return path.with_suffix(".head")


def _tail(path: Path) -> str:
    """The HMAC of the last line, read from the end."""
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 8192))
            lines = f.read().splitlines()
        return str(json.loads(lines[-1])["mac"]) if lines else START
    except FileNotFoundError:
        return START
    except (ValueError, KeyError):
        return "unreadable"


def record(event: str, what: str, outcome: str = "", detail: Any = None, path: Path | None = None) -> None:
    """Add one line. Never raises: a full disk must not stop a refusal. Does nothing where there is no encryption."""
    path = Path(path or FILE)
    if not sealed.available():
        return
    try:
        with _lock, sealed.locked(path):
            try:
                count = int(sealed.read_json(_head_of(path))["lines"])
            except (OSError, ValueError, KeyError):
                count = 0
            row = {"n": count + 1, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event, "what": str(what)[:200], "outcome": str(outcome)[:60]}
            if detail is not None:
                row["digest"] = hashlib.sha256(json.dumps(detail, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8", "replace")).hexdigest()
            mac = _mac(path.parent, _tail(path), row)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps({**row, "mac": mac}, ensure_ascii=False) + "\n")
            sealed.write_json(_head_of(path), {"lines": count + 1, "mac": mac})
    except (OSError, ValueError) as e:
        log.warning("audit line not written: %s", e)


def verify(path: Path | None = None) -> tuple[bool, int, str]:
    """(nothing was changed, number of lines, what is wrong)"""
    path = Path(path or FILE)
    head = _head_of(path)
    if not path.exists() and not head.exists():
        return True, 0, ""
    try:
        before, n = START, 0
        with path.open(encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                row = json.loads(line)
                mac = str(row.pop("mac"))
                if row.get("n") != n or not hmac.compare_digest(mac, _mac(path.parent, before, row)):
                    return False, n, f"Line {n} was changed, or a line before it is missing."
                before = mac
        end = sealed.read_json(head)
    except FileNotFoundError as e:
        return False, 0, f"{Path(str(e.filename)).name} is missing."
    except (ValueError, KeyError, AttributeError, TypeError):
        return False, n, f"Line {n + 1} can't be read."
    except OSError as e:
        return False, 0, str(e)
    if end != {"lines": n, "mac": before}:
        return False, n, f"The log should have {end.get('lines')} lines and has {n}."
    return True, n, ""
