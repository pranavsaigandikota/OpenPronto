"""Jobs that stopped half way because Pronto was closed, crashed or lost power, so that they can be carried on.

Each job with files or code writes down what was asked, the step it is about to take and the steps that are done. The entry goes away
when the job ends, whatever its result. What is left after a start belongs to a job that never ended. Stored in ``data/cut_off.db``,
encrypted like the chats. Nothing is carried on without the user's yes.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path

import psutil

from openpronto.chat.activity import forget_damaged, open_db
from openpronto.config import DATA_DIR
from openpronto.safety import sealed, vault

log = logging.getLogger("jarvis.cut_off")

DB = DATA_DIR / "cut_off.db"
KEEP_DAYS = 7
MOST_STEPS = 60
MOST_TEXT = 200_000


def _alive(pid: int, born: float) -> bool:
    """Whether the very process that wrote an entry still runs. Windows gives numbers of ended processes to new ones."""
    try:
        return abs(psutil.Process(pid).create_time() - born) < 2
    except psutil.NoSuchProcess:
        return False
    except psutil.Error:
        return True


class CutOff:
    """The jobs under way. Never raises, because a job must not fail over its own diary."""

    def __init__(self, path: Path | None = None) -> None:
        self.lock = threading.Lock()
        self.path = Path(path or DB)
        self.open: dict[str, str] = {}              # the chat -> the entry of its job
        self.born = psutil.Process().create_time()
        self.db = open_db(self.path, "CREATE TABLE IF NOT EXISTS open(id TEXT PRIMARY KEY, at REAL, place TEXT, chat TEXT, typed TEXT, text TEXT, folder TEXT, model TEXT, "
                                     "pid INTEGER, born REAL, done TEXT, now TEXT)")

    def _write(self, sql: str, values: tuple) -> None:
        try:
            with self.lock:
                self.db.execute(sql, values)
                self.db.commit()
        except sealed.Error as e:
            log.warning("job under way not written down: %s", e)

    def begin(self, place: str, chat: str, typed: str, text: str = "", folder: str = "", model: str = "") -> str:
        """``place``: "window" or "terminal", which each offer only their own jobs. "" when the job can't be written down."""
        if not typed.strip() or vault.holds_password(text or typed) or len(text) > MOST_TEXT:
            return ""
        job = uuid.uuid4().hex[:8]
        self.open[chat] = job
        self._write("INSERT INTO open VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (job, time.time(), place, chat, typed, text or typed, folder, model, os.getpid(), self.born, "[]", ""))
        return job

    def about_to(self, chat: str, step: str) -> None:
        if job := self.open.get(chat):
            self._write("UPDATE open SET now=? WHERE id=?", (step[:1000], job))

    def did(self, chat: str, step: str = "") -> None:
        """The step announced last is over. ``step`` says what it changed; "" when it changed nothing."""
        job = self.open.get(chat)
        if not job:
            return
        if not step:
            self._write("UPDATE open SET now='' WHERE id=?", (job,))
            return
        try:
            with self.lock:
                row = self.db.execute("SELECT done FROM open WHERE id=?", (job,)).fetchone()
        except sealed.Error:
            return
        done = [*json.loads(row[0] if row else "[]"), step[:1000]][-MOST_STEPS:]
        self._write("UPDATE open SET now='', done=? WHERE id=?", (json.dumps(done, ensure_ascii=False), job))

    def end(self, job: str) -> None:
        for chat in [c for c, j in self.open.items() if j == job]:
            self.open.pop(chat, None)
        if job:
            self._write("DELETE FROM open WHERE id=?", (job,))

    def left(self, place: str) -> list[dict]:
        """The jobs of ``place`` whose Pronto is gone, newest first."""
        self._write("DELETE FROM open WHERE at<?", (time.time() - KEEP_DAYS * 86400,))
        try:
            with self.lock:
                cur = self.db.execute("SELECT * FROM open WHERE place=? ORDER BY at DESC", (place,))
                names = [c[0] for c in cur.description]
                rows = [dict(zip(names, r)) for r in cur.fetchall()]
        except sealed.Error as e:
            log.warning("jobs under way not read: %s", e)
            return []
        return [r | {"done": json.loads(r["done"] or "[]")} for r in rows if not _alive(r["pid"], r["born"])]

    def clear(self) -> None:
        self._write("DELETE FROM open", ())
        forget_damaged(self.path)


def request_again(row: dict) -> str:
    """The same request, with what the first try already did. Raising prices twice would be worse than not finishing."""
    done = "\n".join(f"- {d}" for d in row["done"])
    said = "(You worked on this before and Pronto was closed in the middle. "
    said += f"These steps are done, don't do them again:\n{done}\n" if done else "No change was finished then. "
    if row.get("now"):
        said += f"This step had begun, so look first whether it happened: {row['now']}\n"
    return f"{row['text']}\n\n{said}Look at what is there now, then do only what is still missing.)"


def in_words(row: dict) -> str:
    n = len(row["done"])
    return f"{time.strftime('%d %B, %H:%M', time.localtime(row['at'])).lstrip('0')}. " + (f"{n} change{'s' if n != 1 else ''} finished before it stopped." if n else "Nothing was changed yet.")


_shared: CutOff | None = None
_shared_lock = threading.Lock()


def jobs() -> CutOff:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = CutOff()
        return _shared
