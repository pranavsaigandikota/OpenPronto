"""The user's own folders, searchable by meaning and by words.

Only folders the user picked are read. Text is cut into passages, stored in ``data/library.db`` with a word index (SQLite
FTS5) and, when the small embedding model is installed, a vector for each passage. A search asks both and merges the two
rankings, so an exact name and a vague description both work. Nothing leaves this PC.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
import zlib
from pathlib import Path

import numpy as np

from openpronto.chat.activity import forget_damaged, open_db
from openpronto.config import DATA_DIR, LLM
from openpronto.models import compute

log = logging.getLogger("jarvis.library")

DB = DATA_DIR / "library.db"
TEXT_TYPES = frozenset(
    ".txt .md .markdown .rst .csv .tsv .json .jsonl .yaml .yml .toml .ini .cfg .log .html .htm .xml .tex .srt .vtt .py .pyi .js .jsx .ts .tsx "
    ".mjs .css .scss .java .kt .c .h .cpp .hpp .cs .go .rs .rb .php .swift .sql .sh .ps1 .bat .lua .r .ipynb .pdf .docx".split())
CHUNK, OVERLAP = 1200, 150              # characters
MAX_TEXT = 1_500_000                    # characters read from one file
MAX_BYTES = 40_000_000                  # bigger files are left out
MAX_FILES, MAX_CHUNKS = 20_000, 80_000
CHECK_EVERY_S = 300
_STOP = frozenset("a an and are about any all as at be by can did do does find for from had has have how i in is it its me my of on or please say says search show "
                  "tell that the their them there these this those to was were what when where which who why will with you your notes note file files documents".split())


class Library:
    """The index of the user's folders: indexing in the background, and search by word and by meaning."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path or DB)
        self.lock = threading.RLock()
        self._refreshing = threading.Lock()
        self._vectors: tuple[np.ndarray, np.ndarray] | None = None
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self.stop = threading.Event()
        self.state = ""                 # what the refresh is doing, for the page
        self.db = open_db(self.path, """
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS folders(path TEXT PRIMARY KEY, added REAL NOT NULL, note TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, folder TEXT NOT NULL, mtime REAL NOT NULL, size INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, file INTEGER NOT NULL, line INTEGER NOT NULL, text TEXT NOT NULL, vector BLOB);
            CREATE INDEX IF NOT EXISTS chunk_file ON chunks(file);
            CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(name, text, tokenize='porter unicode61');
        """)
        # Vectors of another embedding model can't be compared, so a changed model means learning them again.
        model = zlib.crc32(LLM.embed_model.encode()) & 0x7FFFFFFF
        if self.db.execute("PRAGMA user_version").fetchone()[0] != model:
            self.db.execute("UPDATE chunks SET vector=NULL")
            self.db.execute(f"PRAGMA user_version={model}")
            self.db.commit()

    # ------------------------------------------------------------ folders
    def folders(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT f.path, f.note, (SELECT COUNT(*) FROM files WHERE folder=f.path) FROM folders f ORDER BY f.added").fetchall()
        return [{"path": p, "note": n, "files": c} for p, n, c in rows]

    def counts(self) -> tuple[int, int, int]:
        """(files, passages, passages with a vector)"""
        with self.lock:
            return self.db.execute("SELECT (SELECT COUNT(*) FROM files), COUNT(*), COUNT(vector) FROM chunks").fetchone()

    def ready(self) -> bool:
        with self.lock:
            return self.db.execute("SELECT 1 FROM chunks LIMIT 1").fetchone() is not None

    def add(self, folder: str | Path) -> str:
        """"" when the folder was added, else why not."""
        p = Path(folder).expanduser().resolve()
        if not p.is_dir():
            return f"There is no folder {p}."
        from openpronto.safety import file_guard

        why = file_guard.network(str(folder), str(folder)) or file_guard.never(p, change=False)
        if why:
            return why
        if p == Path(p.anchor) or p == Path(os.environ.get("SystemRoot", r"C:\Windows")):
            return "That is a whole drive or Windows itself. Pick the folder your documents or code are in."
        for f in self.folders():
            if p.is_relative_to(f["path"]):
                return f"{f['path']} is in the library already, and this folder is inside it."
        with self.lock:
            for f in self.folders():
                if Path(f["path"]).is_relative_to(p):
                    self.remove(f["path"])
            self.db.execute("INSERT INTO folders(path, added) VALUES(?, ?)", (str(p), time.time()))
            self.db.commit()
        from openpronto.safety import file_guard

        file_guard.allow(p, change=False, why="your library")
        self.state = "Pronto starts reading the new folder in a moment."
        self.start()
        self._wake.set()
        return ""

    def remove(self, folder: str) -> None:
        from openpronto.safety import file_guard

        for f in file_guard.folders():
            if f["why"] == "your library" and Path(f["path"]) == Path(folder):
                file_guard.forget(f["path"])
        with self.lock:
            for (fid,) in self.db.execute("SELECT id FROM files WHERE folder=?", (folder,)).fetchall():
                self._drop(fid)
            self.db.execute("DELETE FROM folders WHERE path=?", (folder,))
            self.db.commit()
            self._vectors = None
            self.db.execute("VACUUM")          # the text of removed files must not stay in the database file
        forget_damaged(self.path)

    def _drop(self, fid: int) -> int:
        """Forget one file. Returns how many passages it had."""
        self.db.execute("DELETE FROM words WHERE rowid IN (SELECT id FROM chunks WHERE file=?)", (fid,))
        self.db.execute("DELETE FROM files WHERE id=?", (fid,))
        return self.db.execute("DELETE FROM chunks WHERE file=?", (fid,)).rowcount

    # ------------------------------------------------------------ indexing
    @property
    def reading(self) -> bool:
        """An update is running or about to. ``state`` can also be a lasting message, such as a missing model."""
        return self._refreshing.locked() or (self._wake.is_set() and not _busy())

    def start(self) -> None:
        """Keep the index up to date in the background, as long as there is a folder to index."""
        if not self.folders() or (self._thread and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._loop, name="library", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        self._wake.wait(20)                 # not while Pronto is still starting
        while not self.stop.is_set():
            self._wake.clear()
            if _busy():
                self.state = PAUSED
            else:
                try:
                    self.refresh()
                except Exception:
                    log.exception("library refresh failed")
                    self.state = "The last update failed. Pronto tries again in a few minutes."
            self._wake.wait(CHECK_EVERY_S)

    def refresh(self) -> int:
        """Read new and changed files, forget deleted ones. Returns how many files were read."""
        with self._refreshing:
            read = 0
            for f in self.folders():
                read += self._refresh_folder(f["path"])
            self.state = self._embed_missing()
            return read

    def _refresh_folder(self, folder: str) -> int:
        """Bring the index of one folder up to date. Returns how many files were read."""
        root = Path(folder)
        if not root.is_dir():               # an unplugged drive is not a deleted folder
            self._note(folder, "Not connected right now. Pronto still knows what it read there.")
            return 0
        on_disk = {}
        for p, st in _walk(root):
            if self.stop.is_set():
                return 0
            on_disk[str(p)] = (p, st)
        with self.lock, self.db:
            known = {p: (i, m, s) for i, p, m, s in self.db.execute("SELECT id, path, mtime, size FROM files WHERE folder=?", (folder,))}
            for path in known.keys() - on_disk.keys():      # first, so that deleting files makes room in a full library
                self._drop(known.pop(path)[0])
                self._vectors = None
            others, chunks = self.db.execute("SELECT (SELECT COUNT(*) FROM files WHERE folder<>?), (SELECT COUNT(*) FROM chunks)", (folder,)).fetchone()
        have, read, full = len(known), 0, False
        for n, (path, (p, st)) in enumerate(on_disk.items(), 1):
            if self.stop.is_set():
                return read
            old = known.get(path)
            if old and old[1] == st.st_mtime and old[2] == st.st_size:
                continue
            if not old and (others + have >= MAX_FILES or chunks >= MAX_CHUNKS):
                full = True
                continue
            try:
                path.encode()                   # Windows allows names that are no valid text, and SQLite doesn't
                pieces = _pieces(_text(p))
            except (OSError, UnicodeEncodeError) as e:      # open in another program, for example: keep what is known and try again next time
                log.info("not read for the library: %s (%s)", ascii(path), e)
                continue
            with self.lock, self.db:
                if not self._has(folder):       # removed while this file was being read
                    return read
                if old:
                    chunks -= self._drop(old[0])
                fid = self.db.execute("INSERT INTO files(path, folder, mtime, size) VALUES(?,?,?,?)", (path, folder, st.st_mtime, st.st_size)).lastrowid
                for line, text in pieces:
                    cid = self.db.execute("INSERT INTO chunks(file, line, text) VALUES(?,?,?)", (fid, line, text)).lastrowid
                    self.db.execute("INSERT INTO words(rowid, name, text) VALUES(?,?,?)", (cid, p.name, text))
                self._vectors = None
            read, chunks, have = read + 1, chunks + len(pieces), have + (not old)
            self.state = f"Reading {root.name}: {n:,} of {len(on_disk):,} files"
        self._note(folder, f"The library is full, so only {have:,} of the {len(on_disk):,} files here are in it." if full else "")
        return read

    def _has(self, folder: str) -> bool:
        with self.lock:
            return self.db.execute("SELECT 1 FROM folders WHERE path=?", (folder,)).fetchone() is not None

    def _note(self, folder: str, note: str) -> None:
        with self.lock:
            self.db.execute("UPDATE folders SET note=? WHERE path=?", (note, folder))
            self.db.commit()

    def _embed_missing(self) -> str:
        """Give each passage its vector. Returns what the page should say when some are left without one."""
        while not self.stop.is_set():
            with self.lock:
                rows = self.db.execute("SELECT c.id, f.path, c.text FROM chunks c JOIN files f ON f.id=c.file WHERE c.vector IS NULL LIMIT 32").fetchall()
                left = self.db.execute("SELECT COUNT(*) FROM chunks WHERE vector IS NULL").fetchone()[0]
            if not rows:
                return ""
            if _busy():
                return PAUSED
            self.state = f"Learning what {left:,} passages are about"
            vectors = embed([f"search_document: {Path(p).name}\n{t}" for _i, p, t in rows])
            if vectors is None:
                return _why_no_vectors()    # words still work
            with self.lock:
                self.db.executemany("UPDATE chunks SET vector=? WHERE id=?", [(v.tobytes(), r[0]) for v, r in zip(vectors, rows)])
                self.db.commit()
                self._vectors = None
        return ""

    # ------------------------------------------------------------ searching
    def _by_meaning(self, query: str, limit: int) -> list[int]:
        with self.lock:
            if self._vectors is None:
                rows = self.db.execute("SELECT id, vector FROM chunks WHERE vector IS NOT NULL").fetchall()
                self._vectors = (np.array([r[0] for r in rows]), np.frombuffer(b"".join(r[1] for r in rows), np.float16).reshape(len(rows), -1) if rows else np.zeros((0, 1)))
            ids, matrix = self._vectors
        if not len(ids):
            return []
        q = embed([f"search_query: {query}"])
        if q is None or q.shape[1] != matrix.shape[1]:
            return []
        q32, scores = q[0].astype(np.float32), np.empty(len(ids), np.float32)
        for i in range(0, len(ids), 8192):
            scores[i:i + 8192] = matrix[i:i + 8192].astype(np.float32) @ q32
        best = np.argsort(-scores)[:limit]
        return [int(ids[i]) for i in best if scores[i] > 0.55]        # measured with nomic: related text scores 0.64 and up, unrelated text mostly below 0.52

    def _by_words(self, query: str, limit: int) -> list[int]:
        words = [t for t in re.findall(r"\w+", query.lower()) if t not in _STOP and len(t) > 1][:12]
        if not words:
            return []
        with self.lock:
            return [r[0] for r in self.db.execute("SELECT rowid FROM words WHERE words MATCH ? ORDER BY bm25(words, 3.0, 1.0) LIMIT ?",
                                                  (" OR ".join(f'"{t}"' for t in words), limit))]

    def search(self, query: str, limit: int = 6) -> list[dict]:
        """The best passages, at most two from one file: [{"path", "line", "text"}]."""
        score: dict[int, float] = {}
        for ranking in (self._by_words(query, 40), self._by_meaning(query, 40)):
            for place, cid in enumerate(ranking):
                score[cid] = score.get(cid, 0) + 1 / (60 + place)
        out, per_file = [], {}
        for cid in sorted(score, key=score.get, reverse=True):
            with self.lock:
                row = self.db.execute("SELECT f.path, c.line, c.text FROM chunks c JOIN files f ON f.id=c.file WHERE c.id=?", (cid,)).fetchone()
            if row is None or per_file.get(row[0], 0) >= 2:
                continue
            per_file[row[0]] = per_file.get(row[0], 0) + 1
            out.append({"path": row[0], "line": row[1], "text": row[2]})
            if len(out) >= limit:
                break
        return out


PAUSED = "Paused while Pronto is paused or this PC is busy, on battery or in a game."


def _why_no_vectors() -> str:
    import httpx

    try:
        names = [m.get("name", "") for m in httpx.get(f"{LLM.host.rstrip('/')}/api/tags", timeout=3).json().get("models", [])]
    except Exception:
        return "Ollama isn't answering, so Pronto can only search by word for now."
    if not any(n.split(":")[0] == LLM.embed_model.split(":")[0] for n in names):
        return f"The embedding model {LLM.embed_model} is missing, so Pronto can only search by word."
    return "The embedding model didn't answer. Pronto tries again in a few minutes."


def _busy() -> bool:
    from openpronto.system import resource_monitor

    return resource_monitor.monitor.paused or resource_monitor.monitor.bg_paused


def _walk(root: Path):
    from openpronto.tools.pc_tools import SKIP_DIRS

    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith((".", "$")) and not _is_link(os.path.join(base, d)))
        for name in sorted(files):
            p = Path(base) / name
            if p.suffix.lower() not in TEXT_TYPES or name.startswith(("~$", ".")):
                continue
            try:
                st = p.stat()
                if getattr(st, "st_file_attributes", 0) & 0x401000:      # a OneDrive file that is only online: reading it would download it
                    continue
            except OSError:
                continue
            if 0 < st.st_size <= MAX_BYTES:
                yield p, st


def _is_link(path: str) -> bool:
    try:
        return os.path.islink(path) or bool(getattr(os.lstat(path), "st_file_attributes", 0) & 0x400 and os.path.realpath(path) != os.path.abspath(path))
    except OSError:
        return True


def _text(p: Path) -> str:
    """The words in a file, or "" when there are none. Raises OSError when it can't be opened now."""
    with p.open("rb"):          # python-docx would call a locked file "not found"
        pass
    try:
        kind = p.suffix.lower()
        if kind == ".pdf":
            from pypdf import PdfReader

            out, size = [], 0
            for page in PdfReader(str(p)).pages:
                out.append(page.extract_text() or "")
                size += len(out[-1])
                if size > MAX_TEXT:
                    break
            return "\n".join(out)
        if kind == ".docx":
            import docx

            from docx.table import Table

            out = []
            for block in docx.Document(str(p)).iter_inner_content():        # paragraphs and tables in their order
                if isinstance(block, Table):
                    out += [" | ".join(dict.fromkeys(" ".join(cell.text.split()) for cell in row.cells)) for row in block.rows]      # a merged cell comes several times
                else:
                    out.append(block.text)
            return "\n".join(out)
        with p.open("rb") as f:
            raw = f.read(MAX_TEXT)
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return raw.decode("utf-16", errors="replace")
        return "" if b"\x00" in raw[:4096] else raw.decode("utf-8-sig", errors="replace")
    except Exception as e:                  # broken PDFs raise all sorts of things
        log.info("not read for the library: %s (%s)", p, e)
        return ""


def text_of(p: Path) -> str:
    """The words of a file that is attached to a chat, "" when it is gone, locked, damaged or has none."""
    try:
        text = _text(p)
    except Exception as e:                      # the readers for PDF and Word files raise all kinds
        log.info("could not read %s: %s", p.name, e)
        return ""
    # A picture with the ending .txt
    return "" if sum(c == "\ufffd" or c < " " and c not in "\t\n\r\f" for c in text[:4000]) > len(text[:4000]) * 0.1 else text


def _pieces(text: str) -> list[tuple[int, str]]:
    """[(first line, text)] with a little overlap, cut between lines."""
    text = text.encode("utf-8", "replace").decode("utf-8")      # some PDFs give half characters, which SQLite refuses
    out: list[tuple[int, str]] = []
    now: list[str] = []
    size, first = 0, 1
    for n, line in enumerate(text.replace("\x00", "").splitlines(), 1):
        for part in [line[i:i + CHUNK] for i in range(0, len(line), CHUNK)] or [""]:
            if size + len(part) > CHUNK and now:
                out.append((first, "\n".join(now)))
                keep: list[str] = []
                while now and sum(map(len, keep)) + len(now[-1]) <= OVERLAP:
                    keep.insert(0, now.pop())
                now, first = keep, n - len(keep)
                size = sum(map(len, now))
            now.append(part)
            size += len(part)
    if now:
        out.append((first, "\n".join(now)))
    return [(max(1, line), t) for line, t in out if t.strip()]


def embed(texts: list[str]) -> np.ndarray | None:
    """Unit vectors as float16, or None when there is no embedding model."""
    import httpx

    try:
        r = httpx.post(f"{LLM.host.rstrip('/')}/api/embed", timeout=120, json=compute.final({"model": LLM.embed_model, "input": texts, "keep_alive": "5m", "truncate": True}))
        r.raise_for_status()
        v = np.asarray(r.json()["embeddings"], np.float32)
    except Exception as e:
        log.info("no vectors for the library: %s", e)
        return None
    return (v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)).astype(np.float16)


_shared: Library | None = None
_shared_lock = threading.Lock()


def library() -> Library:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = Library()
        return _shared


_ASKS_LIBRARY = re.compile(
    r"\b(?:in|from|through|across|inside|according to|check|search|look (?:in|at|through)|based on|do) my (?:own )?(?:\w+ )?(?:notes?|documents?|docs|papers?|pdfs?|library|files|code ?base|manuals?|journal|contracts?)\b"
    r"|\bmy (?:\w+ )?(?:notes?|documents?|docs|papers?|pdfs?|library|files|manuals?|journal|contracts?) (?:say|says|mention|mentions|have|has|about|on|for)\b", re.I)


def asks_library(text: str) -> bool:
    """The user asks about what is written in their own files, and Pronto has a library to look in."""
    return bool(_ASKS_LIBRARY.search(text or "")) and library().ready()
