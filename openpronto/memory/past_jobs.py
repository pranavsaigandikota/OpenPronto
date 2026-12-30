"""What Pronto learned from earlier jobs: which step failed, why, and what worked instead.

Written by Pronto's own checks, never by the model, so a wrong story can't become a memory. A lesson is only offered again for
a request that shares its main words. One that was offered several times and seldom went with a finished job is not offered any more,
and the same goes for a skill that Pronto picks by itself. Stored in ``data/past_jobs.db``; the user can clear it on the Activity page.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from pathlib import Path

from openpronto.safety import sealed
from openpronto.chat.activity import forget_damaged, open_db
from openpronto.config import DATA_DIR

log = logging.getLogger("jarvis.past_jobs")

DB = DATA_DIR / "past_jobs.db"
KEEP = 2000
OLD_DAYS = 180                  # programs and folders change; a lesson nobody needed for this long is not offered
TRIES = 4                       # so often a lesson or a skill gets a chance before it is judged
WORTH = 0.5                     # and in this share of those jobs the work has to have been finished
GOOD = frozenset(("changed files", "answered", "done"))
_STOP = frozenset("a an and all are as at be by can could do does every for from get give go have help how i in into is it its just like make me my need new of on one or "
                  "our out please put so some that the their them then there these they this those to up use want was we what when which will with would you your "
                  "file files folder folders pronto".split())


def _words(text: str) -> set[str]:
    text = re.sub(r"[A-Za-z]:[\\/][^\s\"']*", lambda m: " " + Path(m.group(0)).suffix.lstrip("."), text or "")     # paths differ every time; their type matters
    return {re.sub(r"(?:ing|ed|es|s)$", "", w) if len(w) > 4 else w for w in re.findall(r"[a-z][a-z0-9]{2,}", text.lower())} - _STOP


def lessons(changes: list[tuple[str, str, str]], denied: str = "") -> list[str]:
    """From one job's steps, each (tool, what, why it failed or ""): what failed and what then worked."""
    out = []
    for i, (tool, what, why) in enumerate(changes):
        if not why or why == denied:
            continue
        fixed = next((w for t, w, y in changes[i + 1:] if t == tool and not y), "") or next((w for _t, w, y in changes[i + 1:] if not y), "")
        line = f"{what} did not work: {' '.join(why.split())[:220]}" + (f" What worked: {fixed}." if fixed else "")
        if line not in out:
            out.append(line)
    return out[:3]


class PastJobs:
    """The stored lessons, newest ``KEEP`` jobs, in SQLite."""

    def __init__(self, path: Path | None = None) -> None:
        self.lock = threading.Lock()
        self.path = Path(path or DB)
        self.db = open_db(self.path, "CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, at REAL NOT NULL, task TEXT NOT NULL, outcome TEXT NOT NULL, tools TEXT NOT NULL, lessons TEXT NOT NULL);"
                                     "CREATE TABLE IF NOT EXISTS helped(what TEXT PRIMARY KEY, tries INTEGER, good INTEGER, at REAL)")

    def record(self, task: str, outcome: str, tools: list[str], learned: list[str]) -> None:
        try:
            with self.lock:
                # A repair pass is the same job, not a second one.
                self.db.execute("DELETE FROM jobs WHERE task=? AND at>? AND lessons=''", (task[:1000], time.time() - 600))
                self.db.execute("INSERT INTO jobs(at, task, outcome, tools, lessons) VALUES(?,?,?,?,?)", (time.time(), task[:1000], outcome, " ".join(tools)[:500], "\n".join(learned)[:2000]))
                self.db.execute("DELETE FROM jobs WHERE id <= (SELECT MAX(id) FROM jobs) - ?", (KEEP,))
                self.db.commit()
        except sealed.Error as e:              # the answer matters more than the lesson
            log.warning("job not remembered: %s", e)

    def judge(self, used: list[str], outcome: str) -> None:
        """What was given to a job, and how the job ended. A job that the user stopped says nothing about it."""
        if outcome == "stopped" or not used:
            return
        try:
            with self.lock:
                for what in dict.fromkeys(used):
                    self.db.execute("INSERT INTO helped VALUES(?,1,?,?) ON CONFLICT(what) DO UPDATE SET tries=tries+1, good=good+excluded.good, at=excluded.at",
                                    (what[:2000], int(outcome in GOOD), time.time()))
                self.db.execute("DELETE FROM helped WHERE at<?", (time.time() - 2 * OLD_DAYS * 86400,))
                self.db.commit()
        except sealed.Error as e:
            log.warning("not noted whether it helped: %s", e)

    def retired(self) -> dict[str, tuple[int, int]]:
        """Lessons, and skills as "skill:name", that had their chances and seldom went with a finished job: {what: (tries, good)}."""
        try:
            with self.lock:
                rows = self.db.execute("SELECT what, tries, good FROM helped WHERE tries>=? AND good<tries*?", (TRIES, WORTH)).fetchall()
        except sealed.Error:
            return {}
        return {what: (tries, good) for what, tries, good in rows}

    def give_another_chance(self, what: str) -> None:
        with self.lock:
            self.db.execute("DELETE FROM helped WHERE what=?", (what,))
            self.db.commit()

    def like(self, task: str, limit: int = 2) -> list[str]:
        """Lessons from jobs that share most of their main words with this one."""
        want = _words(task)
        if len(want) < 2:
            return []
        try:
            with self.lock:
                rows = self.db.execute("SELECT task, lessons FROM jobs WHERE lessons<>'' AND at>? ORDER BY id DESC LIMIT 400", (time.time() - OLD_DAYS * 86400,)).fetchall()
        except sealed.Error as e:
            log.warning("past jobs not read: %s", e)
            return []
        scored = []
        for old, learned in rows:
            have = _words(old)
            both = len(want & have)
            if both >= 2 and both / min(len(want), len(have)) >= 0.5:
                scored.append((both / len(want | have), learned))
        out: list[str] = []
        gone = self.retired()
        for _s, learned in sorted(scored, key=lambda s: -s[0]):
            for line in learned.splitlines():
                if line not in out and line not in gone:
                    out.append(line)
        return out[:limit]

    def count(self) -> tuple[int, int]:
        with self.lock:
            return self.db.execute("SELECT COUNT(*), COALESCE(SUM(lessons<>''), 0) FROM jobs").fetchone()

    def clear(self) -> None:
        with self.lock:
            self.db.execute("DELETE FROM jobs")
            self.db.execute("DELETE FROM helped")
            self.db.commit()
            self.db.execute("VACUUM")
        forget_damaged(self.path)


_shared: PastJobs | None = None
_shared_lock = threading.Lock()


def past_jobs() -> PastJobs:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = PastJobs()
        return _shared
