"""Pronto's private files, encrypted on the disk: chats, memory, activity, library, routines, tokens.

One random 256-bit key for each data folder. Windows keeps it closed with the user's account (DPAPI) in ``data/data.key``, so a stolen
disk, a copied folder or another account on the PC gets nothing. Databases use SQLCipher (AES-256, each page signed with HMAC-SHA512),
smaller files go through DPAPI as a whole. Files from before are encrypted the first time they are opened.

A program that runs under the user's own account can still ask Windows for the key. Where encryption is missing, as outside Windows,
Pronto works as before and ``status`` says so. An encrypted file that can't be opened is never overwritten: see ``CantOpen``.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import secrets
import sqlite3
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from openpronto.config import DATA_DIR

try:
    if sys.platform != "win32" or os.environ.get("PRONTO_PLAIN_FILES") == "1":
        raise ImportError
    from sqlcipher3 import dbapi2 as cipher
except ImportError:
    cipher = None

log = logging.getLogger("jarvis.sealed")

KEY_NAME = "data.key"
MARK = "PRONTO-SEALED-1\n"
PLAIN = b"SQLite format 3\x00"
Error: tuple = (sqlite3.Error, cipher.Error) if cipher else (sqlite3.Error,)
OperationalError: tuple = (sqlite3.OperationalError, cipher.OperationalError) if cipher else (sqlite3.OperationalError,)
DatabaseError: tuple = (sqlite3.DatabaseError, cipher.DatabaseError) if cipher else (sqlite3.DatabaseError,)
_lock = threading.RLock()
_keys: dict[Path, bytes] = {}


class CantOpen(OSError):
    """The file is encrypted and this Windows account can't open it, for example after it was copied from another PC."""


def _dpapi(data: bytes, protect: bool) -> bytes:
    from openpronto.tools.mcp_oauth import _dpapi as call

    return call(data, protect)


def available() -> bool:
    return cipher is not None


def must_not_start() -> str:
    """Why Pronto must not open, or "". Locked down mode promises encrypted files, so without encryption it stops instead of saving readable ones."""
    from openpronto.safety.modes import SetupMode, mode_manager

    if mode_manager.mode != SetupMode.REGULATED or available() and _windows_can_encrypt():
        return ""
    return "Locked down mode needs encryption, and it is missing or switched off on this PC, so Pronto did not open. Install it again to repair this."


def _windows_can_encrypt() -> bool:
    try:
        return _dpapi(_dpapi(b"test", True), False) == b"test"
    except OSError:
        return False


def _set_aside(folder: Path) -> Path:
    """The files belong to another account or PC. Move all of them with their key to a folder of their own, where nothing is ever replaced."""
    there = folder / f"locked-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
    there.mkdir(parents=True)
    names = [KEY_NAME, "audit.jsonl", "audit.head", *(n for n in DATABASES if _head(folder / n) not in (b"", PLAIN)), *(n for n in FILES if _head(folder / n)[:15] == MARK.encode()[:15])]
    for p in [folder / n for n in names] + [e for n in names if n in DATABASES for e in _beside(folder / n)]:
        if p.exists():
            os.rename(p, there / p.name)
    log.warning("Private files that this Windows account can't open were moved to %s", there)
    return there


def key(folder: Path | None = None, again: bool = False) -> bytes:
    """The key of a data folder. Made the first time, and never replaced: a new one would lock the old files for good."""
    path = Path(os.path.abspath(folder or DATA_DIR)) / KEY_NAME         # not resolve(): that could ask the network
    with _lock:
        if path in _keys:
            return _keys[path]
        if not path.exists():
            fresh = secrets.token_bytes(32)
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(f"{KEY_NAME}.{os.getpid()}.tmp")
            part.write_bytes(base64.b64encode(_dpapi(fresh, True)))
            try:
                os.rename(part, path)           # on Windows this fails when another Pronto was faster; then its key counts
            except FileExistsError:
                part.unlink(missing_ok=True)
        try:
            found = _dpapi(base64.b64decode(path.read_bytes()), False)
            if len(found) != 32:
                raise ValueError("the key is damaged")
        except (OSError, ValueError) as e:
            if again or not _windows_can_encrypt():         # trouble with Windows itself may pass, so nothing is moved
                raise CantOpen(f"Windows can't open {path} for this account") from e
            _set_aside(path.parent)
            return key(folder, again=True)
        _keys[path] = found
        return found


@contextmanager
def locked(path: Path) -> Iterator[None]:
    """One Pronto at a time, over all its programs, for a file that is read and then written. Gives up after two seconds."""
    import msvcrt

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a+b") as f:
        for turn in range(100):
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if turn == 99:
                    raise
                time.sleep(0.02)
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


# ------------------------------------------------------------------ databases
def _head(path: Path) -> bytes:
    try:
        with path.open("rb") as f:
            return f.read(16)
    except FileNotFoundError:
        return b""


def _beside(path: Path) -> list[Path]:
    return [path.with_name(path.name + e) for e in ("-wal", "-shm", "-journal")]


def _unlock(db: Any, folder: Path) -> None:
    db.execute(f"PRAGMA key = \"x'{key(folder).hex()}'\"")


def _counts(db: Any) -> dict[str, int]:
    names = [n for (n,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    return {n: db.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}


def _encrypt(path: Path) -> None:
    """Replace a plain database by its encrypted copy, after the copy was read back. Raises and leaves the old file when anything fails."""
    new = path.with_name(path.name + ".sealing")
    new.unlink(missing_ok=True)
    old = cipher.connect(str(path), timeout=2)
    try:
        if old.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":        # brings in the -wal file; fails while another program has it open
            raise cipher.OperationalError("in use")
        version = old.execute("PRAGMA user_version").fetchone()[0]
        rows = _counts(old)
        old.execute(f"ATTACH DATABASE ? AS sealed KEY \"x'{key(path.parent).hex()}'\"", (str(new),))
        old.execute("SELECT sqlcipher_export('sealed')")
        old.execute(f"PRAGMA sealed.user_version={int(version)}")
        old.commit()
        old.execute("DETACH DATABASE sealed")
    finally:
        old.close()
    check = cipher.connect(str(new))
    try:
        _unlock(check, path.parent)
        good = check.execute("PRAGMA quick_check").fetchone()[0] == "ok" and not check.execute("PRAGMA cipher_integrity_check").fetchall()
        good = good and _counts(check) == rows
    finally:
        check.close()
    if not good:
        new.unlink(missing_ok=True)
        raise cipher.DatabaseError("the encrypted copy is not the same")
    os.replace(new, path)
    for extra in _beside(path):
        extra.unlink(missing_ok=True)


def connect(path: Path | str, **options: Any) -> Any:
    """Like ``sqlite3.connect``, for a database in a data folder. A plain one from before is encrypted first.

    When it can't be encrypted now, as another Pronto has it open, this run uses it as it is. Raises ``CantOpen``
    when Windows can't encrypt at all, instead of a database error that a caller could take for damage.
    """
    path = Path(path)
    head = _head(path)
    if cipher is None:
        if head and head != PLAIN:
            raise CantOpen(f"{path} is encrypted, and this Pronto has no encryption")
        return sqlite3.connect(path, **options)
    with _lock:
        if head == PLAIN:
            try:
                _encrypt(path)
                log.info("%s is encrypted now", path.name)
            except (*Error, OSError) as e:
                path.with_name(path.name + ".sealing").unlink(missing_ok=True)
                log.warning("%s stays as it is for now: %s", path.name, e)
                return cipher.connect(str(path), **options)
        if head and head != PLAIN and not (path.parent / KEY_NAME).exists():
            _set_aside(path.parent)             # without the key nobody can read it
        key(path.parent)                        # before the file is made or touched
        db = cipher.connect(str(path), **options)
        try:
            _unlock(db, path.parent)
        except BaseException:
            db.close()
            raise
        return db


def plain_copy(path: Path) -> bytes:
    """The database without encryption, for an export that must open on another PC."""
    if cipher is None:
        return Path(path).read_bytes()
    db = connect(path)
    try:
        return _exported(db, Path(path))
    finally:
        db.close()


def _exported(db: Any, path: Path) -> bytes:
    out = path.with_name(f"{path.name}.{os.getpid()}.export")
    out.unlink(missing_ok=True)
    try:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        db.execute("ATTACH DATABASE ? AS plain KEY ''", (str(out),))
        db.execute("SELECT sqlcipher_export('plain')")
        db.execute(f"PRAGMA plain.user_version={int(version)}")
        db.commit()
        db.execute("DETACH DATABASE plain")
        return out.read_bytes()
    finally:
        out.unlink(missing_ok=True)


# ------------------------------------------------------------------ smaller files
def read_text(path: Path | str) -> str:
    """A private file, encrypted or from before. Raises as ``Path.read_text`` does, and ``CantOpen``."""
    raw = Path(path).read_text(encoding="utf-8")
    if not raw.startswith(MARK):
        return raw
    if sys.platform != "win32":
        raise CantOpen(f"{path} was encrypted by Windows")
    try:
        return _dpapi(base64.b64decode(raw[len(MARK):]), False).decode("utf-8")
    except (OSError, ValueError) as e:
        raise CantOpen(f"Windows can't open {path} for this account") from e


def write_text(path: Path | str, text: str) -> None:
    """Written beside the old file and then swapped, so a crash leaves the old one. A file this account can't open is put aside first."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = text if cipher is None else MARK + base64.b64encode(_dpapi(text.encode("utf-8"), True)).decode()
    with _lock:
        try:
            if path.exists():
                read_text(path)
        except CantOpen:
            os.rename(path, path.with_name(f"{path.name}.locked-{secrets.token_hex(3)}"))
        except (OSError, ValueError):
            pass
        part = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        part.write_bytes(body.encode("utf-8"))
        os.replace(part, path)


def read_json(path: Path | str) -> Any:
    return json.loads(read_text(path))


def write_json(path: Path | str, data: Any) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False, indent=1))


# ------------------------------------------------------------------ for Settings and the security check
DATABASES = ("memory.db", "activity.db", "past_jobs.db", "library.db", "recall.db", "safety.db", "cut_off.db")
FILES = ("open_chat.json", "workspace_bots.json", "workspace_groups.json", "conversation_backups.json", "routines.json", "routine_files.json",
         "study_decks.json", "phone_chat_auth.json", "USER.md", "MEMORY.md")


def status(folder: Path | None = None) -> dict[str, bool]:
    """Every private file that exists now, and whether it is encrypted."""
    folder = Path(folder or DATA_DIR)
    found = {n: _head(folder / n) != PLAIN for n in DATABASES if _head(folder / n)}
    for n in FILES:
        head = _head(folder / n)
        if head:
            found[n] = head == MARK.encode()[:16]
    return found
