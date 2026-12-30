"""What Pronto did for each request: its thoughts, tool calls, checks, speed, and the exact change to each file.

Kept only on this PC, in ``data/activity.db``, for the Activity page. The newest ``KEEP`` requests stay.
"""
from __future__ import annotations

import difflib
import json
import logging
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from openpronto.safety import sealed
from openpronto.config import DATA_DIR

log = logging.getLogger("jarvis.activity")

DB = DATA_DIR / "activity.db"
KEEP = 300
KEEP_SENT = 2000
MAX_STEPS = 400
MAX_DIFF_FILE = 1_000_000            # bytes; bigger files only get a line saying so
MAX_DIFF = 200_000


class Turn:
    """One request while it is being worked on. Used from one thread."""

    def __init__(self, chat: str, request: str, model: str) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.chat, self.request, self.model = chat, request[:2000], model
        self.began = time.time()
        self.steps: list[dict] = []
        self.tokens_in = self.tokens_out = self.tokens_cached = 0
        self.eval_s = 0.0
        self.saved = False

    def step(self, kind: str, text: str, detail: str = "", ms: float = 0.0, ok: bool = True) -> None:
        """kind: thought | tool | check | answer"""
        if text.strip() and len(self.steps) < MAX_STEPS:
            self.steps.append({"kind": kind, "text": text.strip()[:4000], "detail": detail.strip()[:4000], "ms": round(ms), "ok": ok})

    def spoke(self, chunk: dict) -> None:
        """The figures Ollama adds to the end of a reply."""
        self.tokens_in += chunk.get("prompt_eval_count") or 0
        self.tokens_cached += chunk.get("prompt_eval_cached_count") or 0       # already in the model's memory, so not read again
        self.tokens_out += chunk.get("eval_count") or 0
        self.eval_s += (chunk.get("eval_duration") or 0) / 1e9

    @property
    def speed(self) -> float:
        return self.tokens_out / self.eval_s if self.eval_s > 0.05 else 0.0


def open_db(path: Path, schema: str) -> sqlite3.Connection:
    """Open a database that any thread may use. A damaged one is put aside as ``.bad`` and a new one is made, so Pronto still starts."""
    path = Path(path)
    for attempt in range(2):
        try:
            db = sealed.connect(path, check_same_thread=False)
        except sealed.CantOpen as e:           # touch nothing: the file may open again tomorrow
            log.warning("%s; this run keeps its data in memory", e)
            break
        try:
            db.executescript(schema)
            return db
        except sealed.DatabaseError as e:
            db.close()
            if attempt or isinstance(e, sealed.OperationalError):      # locked or a full disk: the file itself is fine
                log.warning("%s can't be used now (%s); this run keeps its data in memory", path, e)
                db = sqlite3.connect(":memory:", check_same_thread=False)
                db.executescript(schema)
                return db
            log.warning("%s is damaged (%s); starting a new one", path, e)
            _aside(path, ".bad")                # open in another program: the second try ends in memory
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.executescript(schema)
    return db


def _aside(path: Path, ending: str) -> None:
    try:
        path.replace(path.with_name(path.name + ending))
    except OSError:
        return
    for extra in ("-wal", "-shm"):
        path.with_name(path.name + extra).unlink(missing_ok=True)


def forget_damaged(path: Path) -> None:
    """Delete what ``open_db`` put aside. For when the user clears the data that was in it."""
    try:
        path.with_name(path.name + ".bad").unlink(missing_ok=True)
    except OSError as e:
        log.warning("damaged copy of %s not deleted: %s", path, e)


class ActivityLog:
    """The stored turns, in SQLite. Saving never raises, because a log must not break an answer."""

    def __init__(self, path: Path | None = None) -> None:
        self.lock = threading.Lock()
        self.path = Path(path or DB)
        self.db = open_db(self.path, "CREATE TABLE IF NOT EXISTS turns(id TEXT PRIMARY KEY, began REAL, ended REAL, chat TEXT, request TEXT, model TEXT, outcome TEXT, "
                                     "tokens_in INTEGER, tokens_out INTEGER, speed REAL, steps TEXT, tokens_cached INTEGER DEFAULT 0);"
                                     "CREATE TABLE IF NOT EXISTS cloud(at REAL, provider TEXT, model TEXT, characters INTEGER, kinds TEXT)")

    def save(self, turn: Turn, outcome: str) -> None:
        if turn.saved:
            return
        turn.saved = True
        try:
            with self.lock:
                self.db.execute("INSERT OR REPLACE INTO turns VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (
                    turn.id, turn.began, time.time(), turn.chat, turn.request, turn.model, outcome, turn.tokens_in, turn.tokens_out, turn.speed,
                    json.dumps(turn.steps, ensure_ascii=False), turn.tokens_cached))
                self.db.execute("DELETE FROM turns WHERE id NOT IN (SELECT id FROM turns ORDER BY began DESC LIMIT ?)", (KEEP,))
                self.db.commit()
        except sealed.Error as e:            # a log must never break the answer
            log.warning("activity not saved: %s", e)

    def sent(self, provider: str, model: str, characters: int, kinds: list[str]) -> None:
        """One request to a cloud model: when, to whom, how much and what kind of content. Never the text."""
        try:
            with self.lock:
                self.db.execute("INSERT INTO cloud VALUES(?,?,?,?,?)", (time.time(), provider, model, characters, ", ".join(kinds)))
                self.db.execute("DELETE FROM cloud WHERE rowid NOT IN (SELECT rowid FROM cloud ORDER BY rowid DESC LIMIT ?)", (KEEP_SENT,))
                self.db.commit()
        except sealed.Error as e:
            log.warning("cloud request not logged: %s", e)

    def sent_recently(self, limit: int = 30) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT at, provider, model, characters, kinds FROM cloud ORDER BY rowid DESC LIMIT ?", (limit,)).fetchall()
        return [dict(zip(("at", "provider", "model", "characters", "kinds"), r)) for r in rows]

    def recent(self, limit: int = 40) -> list[dict]:
        with self.lock:
            cur = self.db.execute("SELECT * FROM turns ORDER BY began DESC LIMIT ?", (limit,))
            names = [c[0] for c in cur.description]
            rows = [dict(zip(names, r)) for r in cur.fetchall()]
        for r in rows:
            r["steps"] = json.loads(r["steps"] or "[]")
        return rows

    def clear(self) -> None:
        with self.lock:
            self.db.execute("DELETE FROM turns")
            self.db.execute("DELETE FROM cloud")
            self.db.commit()
            self.db.execute("VACUUM")
        forget_damaged(self.path)


def difference(before: Path | None, after: Path | None, name: str) -> str:
    """A unified diff of two versions of one text file; None stands for a file that isn't there."""
    def lines(p: Path | None) -> list[str] | None:
        if p is None:
            return []
        if p.stat().st_size > MAX_DIFF_FILE:
            return None
        raw = p.read_bytes()
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return raw.decode("utf-16", errors="replace").splitlines()
        return None if b"\x00" in raw[:4096] else raw.decode("utf-8", errors="replace").splitlines()

    old, new = lines(before), lines(after)
    if old is None or new is None:
        return f"{name}: too big or not text, so the change is not shown line by line."
    # difflib looks through the file again for each place that changed, which takes seconds for a large file changed all over.
    if len(set(old) ^ set(new)) * (len(old) + len(new)) > 20_000_000 or len(old) * len(new) > 1_000_000_000:
        return f"{name}: {len(old):,} lines before, {len(new):,} after."
    out = "\n".join(difflib.unified_diff(old, new, f"{name} (before)", f"{name} (after)" if after else "(deleted)", lineterm="", n=2))
    return out[:MAX_DIFF] + ("\n[cut: the change is longer than this]" if len(out) > MAX_DIFF else "")


def now() -> dict:
    """The loaded models and the graphics card, right now. For a background thread: it asks two programs."""
    import httpx

    from openpronto.system import resource_monitor
    from openpronto.config import LLM

    used, total, temp = resource_monitor._query_nvidia()
    try:
        loaded = [{"name": m.get("name", ""), "gb": (m.get("size") or 0) / 1e9, "gpu": (m.get("size_vram") or 0) / max(1, m.get("size") or 1)}
                  for m in httpx.get(f"{LLM.host.rstrip('/')}/api/ps", timeout=3).json().get("models", [])]
    except Exception:
        loaded = None
    return {"vram_used": used, "vram_total": total, "temp": temp, "models": loaded}


_shared: ActivityLog | None = None
_shared_lock = threading.Lock()


def activity() -> ActivityLog:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = ActivityLog()
        return _shared
