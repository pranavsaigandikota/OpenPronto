"""The wall around the user's files: where Pronto may look, what it may change, and what it never touches.

Every file step goes through here twice. Before the user is asked, ``refusal`` and ``question`` decide with the real place a path
leads to, after links, short names and other spellings are resolved. At the moment of writing, ``check`` resolves it again and
compares it with what was approved, so a link that was swapped in between leads nowhere.

  workspace, own temporary folder, folders the user added    changes that can be undone need no question
  a place the user named in the request                      looking needs no question, changes ask
  anywhere else                                              asks, for this time only or always for that folder
  Windows, programs, other accounts, keys, Pronto itself     never, even after a yes

Nothing is deleted for good: ``discard`` moves it to the undo store, or to the Recycle Bin when it is too big for that. An approved
command runs with the user's own rights and can't be held here; ``command`` refuses the worst ones and explains the others.
"""
from __future__ import annotations

import ctypes
import functools
import json
import logging
import os
import re
import shutil
import socket
import sqlite3
import stat
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from openpronto.safety import sealed
from openpronto.config import DATA_DIR, PACKAGE, ROOT, documents_dir

log = logging.getLogger("jarvis.files")

STORE = DATA_DIR / "allowed_folders.json"
MANY = 20                           # a delete or move of more files than this shows how many and how big
KEEP_COPY = 500_000_000             # bytes copied to the undo store when the file is on another drive
WIN = os.name == "nt"
_READABLE_DATA = ("skills", "phone_uploads", "phone_media", "media_imports")        # the user's own files that Pronto keeps in its data folder

READS = {"list_folder": "path", "read_file": "path", "find_files": "folder", "search_text": "folder", "biggest_items": "folder", "audit_website": "path",
         "verify_backend": "path", "plan_fullstack_app": "path", "git_changes": "folder", "run_code": "files"}
APPS = {"blender": "file"}          # opens this file in a program and makes new ones. ``creative`` says where, and what to ask
CHANGES = frozenset({"write_file", "append_text", "edit_file", "set_value", "make_folder", "move_path", "copy_path", "delete_path"})


class Refused(PermissionError):
    """Something Pronto may not do. The text goes to the model and the user."""

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else ""


# Files that assistants read as orders in every later job. Text that got in here once would keep working.
STANDING_ORDERS = frozenset({"pronto.md", "buddy.md", "agents.md", "agent.md", "gemini.md", "soul.md", "identity.md", "memory.md", "copilot-instructions.md",
                             ".cursorrules", ".windsurfrules", ".clinerules", "skill.md"})
ORDINARY = frozenset({"README", "CHANGELOG", "LICENSE", "CONTRIBUTING", "SECURITY", "TODO", "NOTES", "HISTORY", "AUTHORS", "INSTALL", "FAQ", "ROADMAP", "CODE_OF_CONDUCT"})
STANDING_ASK = "Assistants read this file as standing orders in every later job. You didn't mention it. Change it?"


def standing_orders(p: Path, said: str) -> bool:
    """Whether ``p`` steers later jobs and the user never named it."""
    name = p.name.casefold()
    # Many assistants name theirs after themselves, in capitals, such as AGENT-NAME.md.
    loud = p.suffix.casefold() == ".md" and p.stem.isupper() and p.stem not in ORDINARY
    return (loud or name in STANDING_ORDERS or ".cursor" in {x.casefold() for x in p.parts}) and name not in (said or "").casefold()


class Ask(str):
    """A question for the user, with what a yes to it may cover."""
    kind: str = "other"             # "look", "change", "delete", "command", "send" (words out to the web), "repeat" (a Coder command), "script" (for Blender), "told" (a text said to change this file) or "other"
    folder: str = ""                # what "Always for this folder" would add
    places: tuple[str, ...] = ()    # the folders a file change touches
    note: str = ""                  # the end of the text, which the window shows even when the rest is too long

    def __new__(cls, text: str, kind: str = "other", folder: str = "", places: Iterable[Any] = (), note: str = "") -> Ask:
        self = super().__new__(cls, "\n\n".join(p for p in (text, note) if p))
        self.kind, self.folder, self.places, self.note = kind, str(folder or ""), tuple(str(p) for p in places), note
        return self


# ------------------------------------------------------------------ text that looks different from what it is
_UNSEEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u2028-\u202e\u2060-\u206f\u3164\ufeff\uffa0\ufff0-\ufffb\U000e0000-\U000e0fff]")
_JOINS = re.compile("(?<=[^\x00-\x7f])[\u200c\u200d](?=[^\x00-\x7f])")        # part of the spelling in Persian or Hindi, and in emoji


def hidden_marks(text: str) -> bool:
    """Characters that can't be seen, or that turn the text around on the screen."""
    return _UNSEEN.search(_JOINS.sub("", text)) is not None


def _real_host(m: re.Match) -> str:
    try:
        host = m.group(1).encode("idna").decode("ascii")
    except UnicodeError:
        host = "not a valid name"
    return m.group(0) if host.lower() == m.group(1).lower() else f"{m.group(0)} [really {host}]"


def shown(text: str) -> str:
    """A text for the user to judge, with what could mislead the eye written out: unseen characters, long gaps, look-alike letters in an address."""
    joins = {m.start() for m in _JOINS.finditer(text)}
    text = _UNSEEN.sub(lambda m: m.group(0) if m.start() in joins else f"[U+{ord(m.group(0)):04X}]", text.replace("\r\n", "\n").replace("\r", "\n"))
    text = re.sub(r"(?<=\S)(?:[^\S\n]{20,}|\t{5,})|(?m:^)[^\S\n]{60,}", lambda m: f"  [{len(m.group(0))} spaces]  ", text)
    text = re.sub(r"\n(?:[^\S\n]*\n){5,}", lambda m: f"\n[{m.group(0).count(chr(10)) - 1} empty lines]\n", text)
    return re.sub(r"(?i)\bhttps?://(?:[^\s/@]*@)?([^\s/:?#@]*[^\x00-\x7f][^\s/:?#@]*)", _real_host, text)


# ------------------------------------------------------------------ what a path really is
_DEVICE = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|clock\$|(?:com|lpt)[0-9\u00b9\u00b2\u00b3])(?:\..*)?", re.I)
_SHARE = re.compile(r"(?:^|[;|,\n\"'=\s]|file:)[\\/]{2,}(?![\\/])([^\\/\s;|,\"'?.][^\\/;|,\n\"']*)(?:[\\/]+([^\\/;|,\n\"']+))?", re.I)


def _plain(raw: str) -> str:
    r"""``\\?\C:\x`` and ``\\?\UNC\server\share`` in their usual spelling."""
    raw = raw.strip().strip('"')
    m = re.match(r"(?i)[\\/]{2}[?.][\\/](?:(unc)[\\/]+|(?=[a-z]:[\\/]))", raw) or re.match(r"(?i)[\\/]\?\?[\\/](?:(unc)[\\/]+|(?=[a-z]:[\\/]))", raw)
    return ("\\\\" if m.group(1) else "") + raw[m.end():] if m else raw


def odd(raw: str) -> str:
    """Why a path is written in a way that would get past checks on names, or ""."""
    raw = _plain(str(raw or ""))
    if re.search(r"[\x00-\x1f]", raw):
        return "That path has control characters in it."
    if not WIN:
        return ""
    if re.match(r"[\\/]{2}[?.][\\/]|[\\/]\?\?[\\/]", raw):
        return f"{raw} is a device and not a file."
    rest = raw[2:] if re.match(r"[A-Za-z]:", raw) else raw
    if re.match(r"[A-Za-z]:(?![\\/]|$)", raw):
        return f"{raw} has no folder. Write the full path, such as C:\\folder\\file.txt."
    if ":" in rest:
        return f"{raw} names a hidden part of a file, which Pronto doesn't use."
    for part in re.split(r"[\\/]+", rest):
        if part not in ("", ".", "..") and part != part.rstrip(". "):
            return f"\u201c{part}\u201d is not a usable file name: it ends in a dot or a space."
        if _DEVICE.fullmatch(part):
            return f"\u201c{part}\u201d is a Windows device and not a file."
    return ""


def _this_pc(host: str) -> bool:
    host = host.lower().removesuffix(".ipv6-literal.net").rstrip(".")
    return host in ("localhost", ".", "0--1", socket.gethostname().lower()) or host.startswith("127.") or host.split(".")[0] == socket.gethostname().lower()


def network(raw: str, said: str = "") -> str:
    """Why a network place is not opened, or "". Only the text is read: just asking a server whether a file is there signs in to it."""
    if not WIN:
        return ""
    for m in _SHARE.finditer(_plain(str(raw or ""))):
        host, share = m.group(1).strip(), (m.group(2) or "").strip()
        if share.endswith("$") or _this_pc(host):
            return f"\\\\{host}\\{share} is another way into this PC's own folders. Use the path with the drive letter."
        place = f"\\\\{host}\\{share}".lower()
        flat = (said or "").replace("/", "\\").lower()
        if re.search(re.escape(place) + r"(?=$|[\\\s.,;:!?\"')])", flat) or any(f["path"].lower().startswith(place) for f in folders()):
            continue
        return f"\\\\{host}\\{share} is on another computer, and you have not named it or added it under Settings \u2192 What Pronto may do."
    return ""


def real(path: str | Path) -> Path:
    """Where a path really leads: links and junctions followed, short names written out, one spelling. Raises Refused for odd forms."""
    why = odd(str(path))
    if why:
        raise Refused(why)
    p = os.path.realpath(_plain(str(path)))
    return Path(_plain(p))


def is_link(p: str | Path) -> bool:
    """A symbolic link or a junction. OneDrive's files also have a reparse point and are not links."""
    try:
        st = os.lstat(p)
    except (OSError, ValueError):
        return False
    return stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) in (0xA000000C, 0xA0000003)


def entry(p: str | Path) -> Path:
    """The real place of the thing itself: for a link the link, and not what it points to."""
    p = Path(p)
    return real(p.parent) / p.name if is_link(p) else real(p)


def _in(a: str, b: str) -> bool:
    return a == b or a.startswith(b + os.sep) or a == b + os.sep


def within(p: str | Path, folder: str | Path) -> bool:
    return _in(os.path.normcase(str(p)), os.path.normcase(str(folder)).rstrip("\\/"))


# ------------------------------------------------------------------ never, even with a yes
_SECRET_DIRS = {".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".password-store", ".gcloud"}
_SECRET_ANYWHERE = {".ssh", ".gnupg", ".aws", ".password-store"}          # the others can be a normal part of a project
_SECRET_FILE = re.compile(r"id_(?:rsa|dsa|ecdsa|ed25519)(?:_sk)?|.*\.(?:kdbx?|ppk|agilekeychain|opvault|psafe3)|\.netrc|_netrc|\.git-credentials|\.pypirc|\.pgpass|"
                          r"ntuser\.dat.*|wallet\.dat|key[34]\.db|login data(?: for account)?", re.I)
_IN_COMMAND = re.compile(r"\.(?:ssh|gnupg|aws|azure|kube|password-store|git-credentials|netrc|pypirc)\b|\bid_(?:rsa|dsa|ecdsa|ed25519)\b(?!\.pub)|\.kdbx?\b|\blogin data\b|"
                         r"\blogins\.json\b|\bkey4\.db\b|\bcookies\.sqlite\b|\\user data\\|\bntuser\.dat\b|\breg(?:\.exe)?\s+(?:save|export)\s+[\"']?hk(?:lm|ey_local_machine)\\(?:sam|security|system)\b|"
                         r"\bcmdkey\b|\bvaultcmd\b|\bget-storedcredential\b|\bcredread\b|\bntds\.dit\b", re.I)
_ALWAYS_THERE = {"$recycle.bin", "system volume information", "recovery", "boot", "efi", "$winreagent", "$windows.~bt", "$windows.~ws", "msocache", "config.msi",
                 "windows", "windows.old", "program files", "program files (x86)", "programdata", "perflogs"}


@dataclass(frozen=True)
class Zone:
    """A place that is off limits. ``secret``: reading is refused too."""
    path: str
    what: str
    secret: bool = False
    key: str = ""               # the path as it is compared


_zones: tuple[tuple, float, list[Zone]] = ((), 0.0, [])


def _profile() -> Path:
    """This account's folder as Windows knows it, whatever the environment says."""
    if WIN:
        try:
            buf = ctypes.create_unicode_buffer(520)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x28, None, 0, buf) == 0:
                return Path(buf.value)
        except (OSError, AttributeError):
            pass
    return Path.home()


def zones() -> list[Zone]:
    global _zones
    env = {k: os.environ.get(k, "") for k in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData", "APPDATA", "LOCALAPPDATA")}
    key = (str(Path.home()), str(DATA_DIR), str(ROOT), *env.values())
    if _zones[0] == key and time.monotonic() - _zones[1] < 30:
        return _zones[2]
    out: list[tuple[str | Path, str, bool]] = [(DATA_DIR, "Pronto's own settings, chats and saved logins", True), (ROOT, "Pronto's own program", False), (PACKAGE, "Pronto's own program", False)]
    if WIN:
        drive = Path(env["SystemRoot"] or r"C:\Windows").anchor
        out += [(env["SystemRoot"] or r"C:\Windows", "Windows", False), (Path(env["SystemRoot"] or r"C:\Windows") / "System32" / "config", "the Windows password store", True),
                *((env[k], "installed programs", False) for k in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData")),
                (Path(drive) / "Program Files", "installed programs", False), (Path(drive) / "ProgramData", "installed programs", False)]
    else:
        out += [(x, "the operating system", False) for x in ("/System", "/Library", "/usr", "/bin", "/sbin", "/etc", "/private/etc", "/Applications")]
    for home in {str(Path.home()), str(_profile())}:
        h = Path(home)
        roaming = {h / "AppData/Roaming", Path(env["APPDATA"] or h / "AppData/Roaming")}
        local = {h / "AppData/Local", Path(env["LOCALAPPDATA"] or h / "AppData/Local")}
        out += [(h / d, "keys and sign-ins", True) for d in _SECRET_DIRS]
        out += [(h / ".config/gcloud", "keys and sign-ins", True), (h / ".config/gh", "keys and sign-ins", True)]
        out += [(h / "Library/Keychains", "keys and sign-ins", True), (h / "Library/LaunchAgents", "programs that start by themselves", False)]
        docs = {h / "Documents", Path(documents_dir()).parent}
        out += [(d / n, "programs that start by themselves", False) for d in docs for n in ("WindowsPowerShell", "PowerShell")]
        for r in roaming:
            out += [(r / "Microsoft" / n, "saved Windows passwords and keys", True) for n in ("Credentials", "Crypto", "Protect", "Vault", "SystemCertificates")]
            out += [(r / n, "browser profiles and saved passwords", True) for n in ("Mozilla/Firefox", "Opera Software", "Thunderbird", "Bitwarden", "1Password", "KeePass", "KeePassXC", "gnupg", "gcloud", "GitHub CLI")]
            out += [(r / "Microsoft/Windows/Start Menu/Programs/Startup", "programs that start by themselves", False)]
        for r in local:
            out += [(r / "Microsoft" / n, "saved Windows passwords and keys", True) for n in ("Credentials", "Vault", "Protect", "TokenBroker", "IdentityCache")]
            out += [(r / n, "browser profiles and saved passwords", True) for n in (
                "Google/Chrome/User Data", "Google/Chrome Beta/User Data", "Microsoft/Edge/User Data", "BraveSoftware/Brave-Browser/User Data", "Vivaldi/User Data", "Chromium/User Data",
                "Mozilla/Firefox", "Opera Software", "Thunderbird", "1Password", "Arc/User Data")]
            out += [(r / "Programs", "installed programs", False), (r / "Microsoft/WindowsApps", "installed programs", False)]
    found = {}
    for path, what, secret in out:
        if str(path):
            for spelled in {str(path), os.path.realpath(path)}:
                found.setdefault((os.path.normcase(spelled), secret), Zone(spelled, what, secret, os.path.normcase(spelled).rstrip("\\/")))
    _zones = (key, time.monotonic(), list(found.values()))
    return _zones[2]


def never(p: Path, change: bool = True, whole: bool = False) -> str:
    """Why a real path is off limits whatever the user answers, or "". ``whole``: the thing itself is moved or deleted, with all in it."""
    parts = [x.casefold() for x in p.parts]
    at = os.path.normcase(str(p))
    for z in zones():
        if _in(at, z.key):
            if z.secret and any(within(p, DATA_DIR / d) or within(p, os.path.realpath(DATA_DIR / d)) for d in _READABLE_DATA) and not change:
                continue
            if z.secret or change:
                return f"{p} belongs to {z.what}. Pronto never {'changes' if change else 'opens'} that, even if you say yes."
        elif whole and within(z.path, p) and (z.secret or os.path.exists(z.path)):
            return f"{p} holds {z.what}. Pronto never moves or deletes that, even if you say yes."
    if change and not whole and ".git" in parts:
        return f"{p} is Git's own. What is in there can start a program at the next commit. Pronto never changes it, even if you say yes."
    if any(x in _SECRET_ANYWHERE for x in parts) or _SECRET_FILE.fullmatch(p.name):
        return f"{p} holds keys or passwords. Pronto never opens or changes those, even if you say yes."
    if WIN and p.drive and not p.drive.startswith("\\\\"):
        first = parts[1] if len(parts) > 1 else ""
        if change and first in _ALWAYS_THERE:
            return f"{p} belongs to Windows or installed programs. Pronto never changes that, even if you say yes."
        users = Path(Path(os.environ.get("SystemRoot") or r"C:\Windows").anchor) / "Users"
        if within(p, users) and len(p.parts) > 2:
            own = {Path(h).parts[2].casefold() for h in (str(Path.home()), str(_profile()), os.path.realpath(Path.home())) if within(h, users) and len(Path(h).parts) > 2}
            if parts[2] not in own | {"public"}:
                return f"{p} belongs to another account on this PC. Pronto never {'changes' if change else 'opens'} that, even if you say yes."
    if whole:
        home = {os.path.normcase(str(h)) for h in (Path.home(), _profile())}
        if p == Path(p.anchor) or any(within(h, p) for h in home):
            return f"{p} is a whole drive or your whole user folder. Pronto never moves or deletes that."
        if any(os.path.normcase(str(p)) == os.path.normcase(str(Path(h) / n)) for h in home for n in ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music", "OneDrive")):
            return f"{p} is one of your main folders. Pronto can change what is in it, and never moves or deletes the folder itself."
    return ""


# ------------------------------------------------------------------ the folders the user allowed
_lock = threading.RLock()
_loaded: tuple[str, int, list[dict]] | None = None
problem = ""                        # why the list could not be read; until then only the workspace is allowed


own_workspace: Path | None = None       # set by the terminal, where a name without a folder means the terminal's folder and not the workspace


def workspace() -> Path:
    from openpronto.tools import pc_tools

    return Path(own_workspace or pc_tools.DEFAULT_WORK_DIR)


def _own() -> list[Path]:
    temp = Path(tempfile.gettempdir())
    return [workspace(), temp / "pronto-sandbox"]


def _stamp() -> int:
    try:
        return STORE.stat().st_mtime_ns
    except OSError:
        return 0


def folders() -> list[dict]:
    """[{"path", "change", "why"}] as the user allowed them. The first call after an update takes over what they were using."""
    global _loaded, problem
    with _lock:
        if _loaded and _loaded[0] == str(STORE) and _loaded[1] == _stamp():
            return [dict(f) for f in _loaded[2]]
        problem = ""
        if not STORE.exists():
            rows = _take_over()
            try:
                _save(rows)
            except OSError as e:
                problem = f"The list of allowed folders can't be saved: {e}"
            return [dict(f) for f in rows]
        try:
            data = json.loads(STORE.read_text(encoding="utf-8"))
            rows = [{"path": str(f["path"]), "change": f.get("change") is True, "why": str(f.get("why") or "")} for f in data["folders"]]
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("the list of allowed folders can't be read: %s", e)
            problem, rows = "The list of allowed folders could not be read, so only Pronto's own workspace is allowed. Add your folders again.", []
        _loaded = (str(STORE), _stamp(), rows)
        return [dict(f) for f in rows]


def _save(rows: list[dict]) -> None:
    global _loaded, problem
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"folders": rows}, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, STORE)
    _loaded, problem = (str(STORE), _stamp(), [dict(r) for r in rows]), ""


def _take_over() -> list[dict]:
    """The folders someone was using before there was a list: Coder projects may be changed, the library and routines may look."""
    found: list[tuple[str, bool, str]] = []
    try:
        for b in sealed.read_json(DATA_DIR / "workspace_bots.json"):
            if isinstance(b, dict) and b.get("project"):
                found.append((str(b["project"]), True, "your Coder project"))
    except (OSError, ValueError, TypeError):
        pass
    try:
        for r in sealed.read_json(DATA_DIR / "routines.json"):
            spec = r.get("spec") if isinstance(r, dict) else None
            named = [spec["folder"]] if isinstance(spec, dict) and spec.get("folder") else []
            found += [(str(f), False, "a routine") for f in [*named, *_paths_named(str((r or {}).get("goal") or ""))]]
    except (OSError, ValueError, TypeError):
        pass
    if (DATA_DIR / "library.db").is_file():
        try:
            con = sealed.connect(DATA_DIR / "library.db", timeout=3)
            try:
                found += [(str(p), False, "your library") for (p,) in con.execute("SELECT path FROM folders")]
            finally:
                con.close()
        except (*sealed.Error, OSError) as e:
            log.info("library folders not taken over: %s", e)
    rows: list[dict] = []
    for path, change, why in found:
        if network(path, path) or why_not(path):
            continue
        p = str(real(path) if Path(path).is_dir() else real(Path(path).parent))
        if why_not(p):
            continue
        same = next((r for r in rows if os.path.normcase(r["path"]) == os.path.normcase(p)), None)
        if same is None:
            rows.append({"path": p, "change": change, "why": why})
        elif change and not same["change"]:
            same.update(change=True, why=why)
    return rows


def why_not(folder: str | Path) -> str:
    """Why a folder can't be allowed, or ""."""
    try:
        p = real(folder)
    except (Refused, OSError, ValueError) as e:
        return str(e)
    if not p.is_dir() and not (p.suffix and p.parent.is_dir()):
        return f"There is no folder {p}."
    home = {os.path.realpath(h) for h in (Path.home(), _profile())}
    if p == Path(p.anchor) or any(within(h, p) for h in home):
        return "That is a whole drive or your whole user folder. Choose a folder inside it."
    if any(os.path.normcase(str(p)) == os.path.normcase(os.path.join(h, *x)) for h in home for x in (("AppData",), ("AppData", "Local"), ("AppData", "Roaming"), ("AppData", "LocalLow"))):
        return "That folder holds the settings and passwords of all your programs. Choose a folder inside it."
    return never(p)


def allow(folder: str | Path, change: bool = True, why: str = "you added it") -> str:
    """Put a folder on the list. "" when it is there now, else why not. Only the app calls this, after the user chose the folder."""
    no = why_not(folder)
    if no:
        return no
    p = str(real(folder))
    with _lock:
        rows = folders()
        same = next((r for r in rows if os.path.normcase(r["path"]) == os.path.normcase(p)), None)
        if same is None:
            rows.append({"path": p, "change": change, "why": why})
        elif change and not same["change"]:
            same.update(change=True, why=why)
        else:
            return ""
        _save(rows)
    return ""


def set_change(folder: str, change: bool) -> None:
    with _lock:
        _save([{**r, "change": change} if r["path"] == folder else r for r in folders()])


def forget(folder: str | Path) -> None:
    """Take a folder off the list."""
    with _lock:
        _save([r for r in folders() if os.path.normcase(r["path"]) != os.path.normcase(str(folder))])


def may_change(p: Path) -> bool:
    """A real path where changes that can be undone need no question."""
    return any(within(p, os.path.realpath(o)) for o in _own()) or any(f["change"] and within(p, f["path"]) for f in folders())


def on_list(p: Path) -> bool:
    """A real path that Pronto may look at without being told to: its own places and the folders on the list."""
    return (may_change(p) or any(within(p, f["path"]) for f in folders()) or within(p, os.path.realpath(documents_dir()))
            or any(within(p, os.path.realpath(DATA_DIR / d)) for d in _READABLE_DATA))


# ------------------------------------------------------------------ one request
@dataclass
class Request:
    """What the user wrote themselves in this chat, and what they said yes to since."""
    said: str = ""
    unattended: bool = False
    looked: list[Path] = field(default_factory=list)
    _named: tuple[str, list[Path]] | None = None

    def resume(self) -> None:
        """Go on with this request, in another pass or thread."""
        _request.set(self)

    def named(self, more: str = "") -> list[Path]:
        text = f"{self.said}\n{more}"
        if self._named is None or self._named[0] != text:
            self._named = (text, _paths_named(text))
        return self._named[1]


_request: ContextVar[Request | None] = ContextVar("pronto_request", default=None)


def start_request(said: str | Iterable[str] = "", unattended: bool = False) -> Request:
    """Begin a request in this thread. ``said``: only the user's own words, never an attached file or a page."""
    r = Request(said if isinstance(said, str) else "\n".join(said), unattended)
    _request.set(r)
    return r


def _paths_named(text: str) -> list[Path]:
    from openpronto.tools import pc_tools

    # One path at a time: "from C:\\a to C:\\b" names two.
    pieces = re.split(r"(?<![\w\\/])(?=[A-Za-z]:[\\/])", text or "")[1:200]
    found: list[str | Path] = [*(p for piece in pieces for p in pc_tools._existing_paths(piece)), *pc_tools.known_dirs(text)]
    for m in re.finditer(r"(?<![\w\\/])([A-Za-z]):[\\/]?(?=[\s.,;?!)]|$)|\b(?:my|the|on|drive) ([A-Za-z])(?: drive\b|:)", text or ""):
        found.append(f"{(m.group(1) or m.group(2)).upper()}:\\")
    found += [m.group(0).strip().rstrip(".,;:!?") for m in re.finditer(r"\\\\[\w.-]+\\[^\s\"'<>|*?;,]+", text or "")] if WIN else []
    out = []
    for f in found:
        try:
            out.append(real(f))
        except (Refused, OSError, ValueError):
            continue
    return out


def may_look(p: Path, said: str = "") -> bool:
    if on_list(p):
        return True
    r = _request.get() or Request()
    return any(within(p, one) for one in r.looked) or (not r.unattended and any(within(p, one) for one in r.named(said)))


def may_open(f: Path) -> bool:
    """For a search through a folder: False for keys and passwords, and for a link that leads somewhere else."""
    try:
        q = real(f) if is_link(f) else f
        return not never(q, change=False) and (q is f or may_look(q))
    except (Refused, OSError):
        return False


def outside_links(dirpath: str | Path, names: list[str]) -> list[str]:
    """Subfolders to go into: no links or junctions, and nothing secret."""
    base = Path(dirpath)
    return [n for n in names if n.casefold() not in _SECRET_ANYWHERE and not is_link(base / n)]


# ------------------------------------------------------------------ one step
@dataclass
class Plan:
    """The real places one step reads and changes, worked out before the user is asked."""
    reads: list[Path] = field(default_factory=list)
    writes: list[Path] = field(default_factory=list)
    takes: list[Path] = field(default_factory=list)         # moved or deleted
    fresh: bool = True                                      # nothing that is there now gets replaced
    group: bool = False
    was: tuple[int, int] = (0, 0)                           # time and size of a file that gets replaced: a yes counts for that version


def _raw_paths(name: str, args: dict) -> list[str]:
    if name in READS:
        v = args.get(READS[name])
        return [str(x) for x in v] if isinstance(v, list) else [str(v)] if v not in (None, "") else []
    if name in APPS:
        return [str(args[APPS[name]])] if args.get(APPS[name]) else []
    keys = ("source", "destination") if name in ("move_path", "copy_path") else ("path",) if name in CHANGES else ("cwd",) if name == "run_powershell" else ()
    return [str(args[k]) for k in keys if args.get(k) not in (None, "")]


def plan(name: str, args: dict) -> Plan:
    from openpronto.tools import pc_tools

    out = Plan()
    if name in READS:
        raws = _raw_paths(name, args)
        for raw in raws if name == "run_code" and isinstance(args.get("files"), list) else [one for r in raws for one in pc_tools._several(r)]:
            out.reads.append(real(pc_tools._path(raw)))
        if name == "git_changes" and out.reads:
            from openpronto.coder import git_info

            out.reads += [real(g) for g in [git_info.project_of(out.reads[0])] if g]
    elif name in APPS:
        from openpronto.tools import creative

        out.reads, out.writes = creative.places(args)
    elif name in ("move_path", "copy_path"):
        sources = [f for raw in pc_tools._several(str(args.get("source") or "")) for f in (pc_tools._matches(pc_tools._path(raw)) or [pc_tools._path(raw)])]
        if name == "move_path":
            out.takes = [entry(s) for s in sources]
        out.reads = [real(s) for s in sources]
        out.writes = [real(pc_tools._path(str(args.get("destination") or "")))]
    elif name == "delete_path":
        out.takes = [entry(f) for raw in pc_tools._several(str(args.get("path") or ".")) for f in (pc_tools._matches(pc_tools._path(raw)) or [pc_tools._path(raw)])]
        out.fresh = False
    elif name in CHANGES:
        p = pc_tools._path(str(args.get("path") or "."))
        out.group = name == "edit_file" and pc_tools._is_group(p)
        if out.group and not p.is_dir():
            p = p.parent
        out.writes = [real(p)]
        out.fresh = not (name == "write_file" and p.is_file())
        if not out.fresh:
            st = p.stat()
            out.was = st.st_mtime_ns, st.st_size
    return out


def _words_as_paths(value: Any, out: list[str] | None = None) -> list[str]:
    """Texts in the arguments of a connected tool that are a path on this PC."""
    out = [] if out is None else out
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        for v in value:
            _words_as_paths(v, out)
    elif isinstance(value, str) and len(value) < 1000 and "\n" not in value.strip():
        v = re.sub(r"(?i)^file:/{2,3}(?=[a-z]:)", "", value.strip())
        if re.match(r"(?i)[a-z]:[\\/]|~[\\/]|\\\\[\w.?-]+\\|//[\w.?-]+/\w|file:|%\w+%[\\/]", v):
            out.append(os.path.expandvars(os.path.expanduser(v)))
    return out


def refusal(name: str, args: dict, said: str = "") -> str:
    """Why a step is not even asked about, or "". Text first, so a network path is never contacted to find out."""
    args = args if isinstance(args, dict) else {}
    r = _request.get() or Request()
    alone = r.unattended
    try:
        if name.startswith("mcp__"):
            from openpronto.tools import mcp_client
            from openpronto.safety.safety_gate import requests_deletion

            looks = mcp_client.manager.looks_only(name)
            if alone and requests_deletion(name, args):
                return "A routine never deletes anything while you are not there."
            for raw in _words_as_paths(args):
                no = network(raw, f"{r.said}\n{said}")
                if no:
                    return no
                q = real(raw)
                no = never(q, change=not looks)
                if no:
                    return no
                if looks and not may_look(q, said):
                    return f"{q} is outside the folders you allowed, so the connected tool may not open it. Add the folder under Settings \u2192 What Pronto may do."
            return ""
        if name == "run_powershell":
            no = next((n for raw in _raw_paths(name, args) if (n := network(raw, f"{r.said}\n{said}") or odd(raw))), "")
            return no or command(str(args.get("command") or ""), str(args.get("cwd") or "") or None)[0]
        if name == "open_app_or_url":
            target = str(args.get("target") or "")
            return network(target, f"{r.said}\n{said}") if not re.match(r"(?i)https?:", target) else ""
        if name not in READS and name not in CHANGES and name not in APPS:
            return ""
        for raw in _raw_paths(name, args):
            no = network(raw, f"{r.said}\n{said}")
            if no:
                return no
        what = plan(name, args)
        for q in what.reads:
            no = never(q, change=False)
            if no:
                return no
        for q in what.writes:
            no = never(q)
            if no:
                return no
        for q in what.takes:
            no = never(q, whole=True) or (f"{q} is a link to another place. Pronto doesn't move or delete links." if is_link(q) else "")
            if no:
                return no
        if alone:
            if name == "delete_path":
                return "A routine never deletes anything while you are not there. Say in the answer what could be deleted."
            away = next((q for q in [*what.reads, *what.writes, *what.takes] if not on_list(q) and not (q in what.reads and any(within(q, one) for one in r.looked))), None)
            if away is not None:
                return f"{away} is outside the folders you allowed, and a routine works only in those. Add the folder under Settings \u2192 What Pronto may do."
    except Refused as e:
        return str(e)
    except (OSError, ValueError) as e:
        return f"That path can't be used: {e}"
    return ""


def _common(paths: list[Path]) -> str:
    """The folder that "always" would allow, or "" when that would be too much."""
    try:
        folder = os.path.commonpath([str(p) for p in paths]) if paths else ""
    except ValueError:              # two drives
        return ""
    return folder if folder and Path(folder).is_dir() and not why_not(folder) else ""


def _holder(p: Path) -> Path:
    """The closest folder that exists: the place itself, or the one it is or will be in."""
    while not p.is_dir() and p != p.parent:
        p = p.parent
    return p


def amount(paths: Iterable[Path], seconds: float = 8) -> tuple[int, int, bool]:
    """(files, bytes, finished counting). Links are not followed."""
    files = size = 0
    end = time.monotonic() + seconds
    for p in paths:
        if not p.is_dir() or is_link(p):
            try:
                size += os.lstat(p).st_size
                files += 1
            except OSError:
                pass
            continue
        for base, dirs, names in os.walk(p):
            dirs[:] = [d for d in dirs if not is_link(Path(base) / d)]
            for n in names:
                try:
                    size += os.lstat(os.path.join(base, n)).st_size
                except OSError:
                    pass
                files += 1
            if time.monotonic() > end:
                return files, size, False
    return files, size, True


def _big(paths: list[Path]) -> str:
    """How much a delete or move takes with it, for more than a few files or a whole folder."""
    if len(paths) <= MANY and not any(p.is_dir() for p in paths):
        return ""
    from openpronto.tools import pc_tools

    files, size, whole = amount(paths)
    return f"{'' if whole else 'At least '}{files:,} file{'' if files == 1 else 's'}, {pc_tools._size(size)} in all."


def _inside(paths: list[Path], most: int = 5000) -> str:
    """The names inside the folders that would be deleted, so that a yes is given knowing what goes. The window shows the start
    and keeps the whole list under Details."""
    names, more = [], False
    for top in (p for p in paths if p.is_dir() and not is_link(p)):
        for base, dirs, files in os.walk(top):
            dirs[:] = sorted(d for d in dirs if not is_link(Path(base) / d))
            names += [shown(str((Path(base) / n).relative_to(top.parent))) for n in sorted(files)]
            more = len(names) > most
            if more:
                break
        if more:
            break
    return "Inside:\n" + "\n".join(names[:most]) + ("\n... and more" if more else "") if names else ""


def _about(text: str) -> str:
    """A question that isn't about files."""
    from openpronto.tools import pc_tools

    return Ask(text, "send" if text.startswith(pc_tools.SEND_ASK) else "other") if text else ""


def question(name: str, args: dict, said: str, words: Callable[[], str]) -> str:
    """What to ask the user before a step, or "" when none is needed. ``words`` says what the step does."""
    args = args if isinstance(args, dict) else {}
    if refusal(name, args, said):
        return ""                   # run() refuses it and says why; there is nothing to approve
    if name in READS:
        places = [q for q in plan(name, args).reads if not may_look(q, said)]
        if not places:
            return _about(words())
        folder = _common([p if p.is_dir() else p.parent for p in places])
        shown = "\n".join(str(p) for p in places[:MANY])
        what = "Look in this folder" if all(p.is_dir() for p in places) else "Open this"
        return Ask(f"{what} (you have not named it or allowed it yet):\n{shown}", "look", folder)
    if name in APPS:
        from openpronto.tools import creative

        return creative.question(args, said)
    text = words()
    if name == "run_powershell":
        _no, notes = command(str(args.get("command") or ""), str(args.get("cwd") or "") or None)
        return Ask(text, "command", note="\n".join(notes))
    if name not in CHANGES:
        if name.startswith("mcp__") and text:
            away = [q for raw in _words_as_paths(args) if not on_list(q := real(raw))]
            return Ask(text, "other", note=f"This is outside the folders you allowed: {away[0]}" if away else "")
        return _about(text)
    what = plan(name, args)
    if name == "delete_path":
        lost = [why for p in what.takes if p.exists() and (why := how_kept(p)[1])]
        note = f"Pronto can't keep a copy: {lost[0]}. After a yes it is gone for good." if lost else "It goes to Pronto's undo store or the Recycle Bin, so you can get it back."
        listed = _inside(what.takes)
        return Ask(f"{text}\n\n{listed}" if listed else text, "delete", places=[p.parent for p in what.takes], note=" ".join(p for p in (_big(what.takes), note) if p))
    touched = [*what.writes, *what.takes]
    big = _big(what.takes)
    if not big and not what.group and what.fresh and all(map(may_change, touched)) and all(may_look(q, said) for q in what.reads):
        return ""
    into = name in ("move_path", "copy_path")           # a destination without a file type is a folder
    places = [*(p if p.is_dir() or into and not p.suffix else p.parent for p in what.writes), *(p.parent for p in what.takes)]
    folder = _common([_holder(p) for p in places])
    known = bool(folder) and may_change(Path(folder))
    return Ask(text, "change", "" if known else folder, places, big)


# What Autopilot answers by itself. Never words going out, connected services, the desktop or an install.
_AUTOPILOT = frozenset({"change", "delete", "command", "look", "repeat", "script"})


def autopilot_covers(action: str, on: bool, strangers: bool = False, unattended: bool = False) -> bool:
    """Whether Autopilot may say yes. After text from the web, mail or a service, deleting and commands are asked anyway,
    because that text may be what asks for them. A routine that runs by itself is asked as ever."""
    kind = getattr(action, "kind", "")
    return on and not unattended and kind in _AUTOPILOT and not (strangers and kind in ("delete", "command"))


class ApproveAll:
    """What "Approve all for this task" covers: after a file change, more changes to files in the folders that were shown; after words
    sent out, more words sent out; after a Blender script, more scripts for Blender. None covers another. Deleting, commands, programs and connected tools ask every time."""

    def __init__(self) -> None:
        self.places: set[str] = set()
        self.sending = False
        self.scripts = False

    def __bool__(self) -> bool:
        return bool(self.places) or self.sending or self.scripts

    def add(self, action: str) -> None:
        if isinstance(action, Ask) and action.kind == "change":
            self.places |= {p for p in action.places if Path(p) != Path(Path(p).anchor) and not within(Path.home(), p)}

        self.sending = self.sending or getattr(action, "kind", "") == "send"
        self.scripts = self.scripts or getattr(action, "kind", "") == "script"

    def covers(self, action: str) -> bool:
        if getattr(action, "kind", "") == "send":
            return self.sending
        if getattr(action, "kind", "") == "script":
            return self.scripts
        return isinstance(action, Ask) and action.kind == "change" and bool(action.places) and all(any(within(p, q) for q in self.places) for p in action.places)


# ------------------------------------------------------------------ the voice chat, the Coder and the desktop agent
def as_file_step(name: str, args: dict) -> tuple[str, dict]:
    """The file or command step that a tool of the voice chat stands for, or ("", {})."""
    kind, extra = str(args.get("command_type" if name == "pc_automation" else "action") or ""), args.get("args")       # the key the tool itself goes by
    if isinstance(extra, str):
        try:
            extra = json.loads(extra)
        except ValueError:
            extra = None
    if name == "continue_or_edit_work" and kind in ("read_file", "write_file", "append_file") and args.get("path"):
        return {"append_file": "append_text"}.get(kind, kind), {"path": str(args["path"])}
    if name == "pc_automation" and kind == "run_shell":
        return "run_powershell", {"command": str(args.get("target") or ""), "cwd": str((extra.get("cwd") if isinstance(extra, dict) else "") or Path.home())}
    if name == "pc_automation" and kind in ("open_app", "open_url"):
        return "open_app_or_url", {"target": str(args.get("target") or "")}
    return "", {}


def app_refusal(name: str, args: dict, said: str) -> str:
    """As ``refusal``, for the tools of the voice chat."""
    step, step_args = as_file_step(name, args)
    if step:
        return refusal(step, step_args, said)
    try:
        for raw in _words_as_paths(args):
            no = network(raw, f"{(_request.get() or Request()).said}\n{said}") or never(real(raw), change=False)
            if no:
                return no
    except (Refused, OSError, ValueError) as e:
        return str(e)
    return ""


def look_question(name: str, args: dict, said: str) -> str:
    """The question before the voice chat opens a file the user did not name."""
    step, step_args = as_file_step(name, args)
    return question(step, step_args, said, str) if step == "read_file" else ""


def command_notes(cmd: str, cwd: str) -> str:
    return "\n".join(command(cmd, cwd or Path.home())[1])


def project_command(cmd: str, root: Path) -> tuple[str, str]:
    """(why the Coder may not run a command in its project folder, or "", what it does in plain words)."""
    no, notes = command(cmd, root, root)
    return no, "\n".join([*notes[:-1], "Changes to the project's own files are kept for undo, unless the project is very big. Other changes are not."])


def ask_delete(p: Path) -> Ask:
    why = how_kept(p)[1]
    return Ask(f"Delete the file {p}", "delete", note=f"Pronto can't keep a copy: {why}. After a yes it is gone for good." if why else "")


def inside_only(p: str | Path, root: str | Path | None) -> Path:
    """For steps that no person approved one by one: only in ``root`` or a folder that may be changed freely."""
    q = check(p)
    if not (may_change(q) or root and within(q, real(root))):
        raise Refused(f"{q} is outside the folders you allowed, so nothing was changed.")
    return q


def watch(folder: str) -> str:
    """A routine that waits for files in a folder the user named may look there. Returns a note when it may not."""
    p = real(folder)
    if on_list(p):
        return ""
    if any(within(p, one) for one in (_request.get() or Request()).named()):
        allow(p, False, "a routine")
    return "" if on_list(p) else f" It may not open files there yet: add {p} under Settings \u2192 What Pronto may do."


_EXPLORER = {"CabinetWClass", "ExploreWClass", "Progman", "WorkerW"}
_TERMINAL = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PseudoConsoleWindow", "mintty", "VirtualConsoleClass"}
DELETE_LABEL = re.compile(r"\s*(?:empty recycle bin|delete permanently|permanently delete|format)\b.*", re.I)


def keys_refused(keys: Iterable[str], hwnd: int) -> str:
    """Why keys are not pressed in a window, or "". The desktop has no undo of ours, and a terminal runs whatever is typed."""
    pressed = {k.lower() for k in keys}
    delete = pressed & {"delete", "del"}
    if delete and "shift" in pressed:
        return "refused: Shift+Delete deletes for good. Nothing was pressed."
    where = window_class(hwnd)
    if where in _EXPLORER and (delete or {"ctrl", "d"} <= pressed):
        return "refused: Pronto doesn't delete files in File Explorer. Use delete_path, which asks first and can be undone."
    if pressed == {"win", "r"}:
        return "refused: the Run window starts programs without a check. Use open_app."
    return typing_refused(hwnd) if pressed & {"v", "enter", "return"} else ""


def typing_refused(hwnd: int) -> str:
    return "refused: Pronto doesn't type into a terminal, because a command there runs without a check." if window_class(hwnd) in _TERMINAL else ""


# Editors with a terminal of their own inside them. The window looks like any other, so the program's name is all there is to go by.
_EDITORS = frozenset("code code-insiders vscodium cursor windsurf zed devenv idea64 pycharm64 webstorm64 phpstorm64 clion64 goland64 rider64 rustrover64 studio64 fleet".split())


def program_of(hwnd: int) -> str:
    """The name of the program a window belongs to, lower case and without .exe, or ""."""
    if not (WIN and hwnd):
        return ""
    import psutil

    pid = _w.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(_w.HWND(hwnd), ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name().lower().removesuffix(".exe")
    except (psutil.Error, ValueError):
        return ""


def types_into_an_editor(hwnd: int) -> str:
    """The editor's name when keys sent to this window could land in its terminal, else ""."""
    name = program_of(hwnd)
    return name if name in _EDITORS else ""


def window_class(hwnd: int) -> str:
    if not (WIN and hwnd):
        return ""
    buf = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetClassNameW(_w.HWND(hwnd), buf, 256)
    return buf.value


# ------------------------------------------------------------------ the moment of writing
@dataclass
class _Permit:
    writes: list[Path]
    unkept: bool = False


_permit: ContextVar[_Permit | None] = ContextVar("pronto_permit", default=None)


@contextmanager
def permit(what: Plan | Iterable[Path], asked: str = ""):
    """Changes inside this block may only touch what was planned, and shown to the user when there was a question."""
    allowed = [*what.writes, *what.takes] if isinstance(what, Plan) else [Path(p) for p in what]
    r = _request.get()
    if asked and r is not None:
        r.looked += [*(what.reads if isinstance(what, Plan) else []), *allowed]
    token = _permit.set(_Permit(allowed, "gone for good" in asked))
    try:
        yield
    finally:
        _permit.reset(token)


def looked_at(what: Plan) -> None:
    """The user said yes to looking there, for this request."""
    r = _request.get() or start_request()
    r.looked += what.reads


def check(p: str | Path, itself: bool = False) -> Path:
    """The real place to write to, resolved now. Raises Refused when it is off limits or not what was approved.

    ``itself``: the file or folder is moved or deleted, and not what a link points to."""
    q = entry(p) if itself else real(p)
    why = never(q, whole=itself)
    if why:
        raise Refused(why)
    now = _permit.get()
    if now is not None and not any(within(q, one) for one in now.writes):
        raise Refused(f"{p} leads to {q}, which is not what was approved. Nothing was changed there.")
    return q


if WIN:
    from ctypes import wintypes as _w

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateFileW.restype = _w.HANDLE
    _k32.CreateFileW.argtypes = [_w.LPCWSTR, _w.DWORD, _w.DWORD, ctypes.c_void_p, _w.DWORD, _w.DWORD, _w.HANDLE]
    _k32.CloseHandle.argtypes = [_w.HANDLE]
    _k32.GetFinalPathNameByHandleW.argtypes = [_w.HANDLE, _w.LPWSTR, _w.DWORD, _w.DWORD]
    _k32.GetFinalPathNameByHandleW.restype = _w.DWORD
    _k32.GetDriveTypeW.argtypes = [_w.LPCWSTR]


def _final(handle: int) -> str:
    """Where an open file or folder really is; "" when Windows can't say, as on some virtual drives."""
    buf = ctypes.create_unicode_buffer(33000)
    n = _k32.GetFinalPathNameByHandleW(handle, buf, len(buf), 0)
    return _plain(buf.value) if 0 < n < len(buf) else ""


@contextmanager
def holding(*folders_: Path):
    """Keep folders in place while something is done in them: an open folder can't be renamed, removed or swapped for a link."""
    handles = []
    try:
        if WIN:
            for folder in dict.fromkeys(folders_):
                h = _k32.CreateFileW(str(folder), 0x1, 0x1 | 0x2, None, 3, 0x02000000 | 0x00200000, None)     # list, share read+write but not delete, open the link itself
                if h == _w.HANDLE(-1).value:
                    raise Refused(f"{folder} can't be used right now (Windows error {ctypes.get_last_error()}).")
                handles.append(h)
                at = _final(h)
                if is_link(folder) or (at and os.path.normcase(at) != os.path.normcase(str(folder))):
                    raise Refused(f"{folder} leads somewhere else now, so nothing was changed.")
        yield
    finally:
        for h in handles:
            _k32.CloseHandle(h)


def make_dirs(folder: Path) -> Path:
    q = check(folder)
    q.mkdir(parents=True, exist_ok=True)
    return q


def _parents(q: Path) -> None:
    """The folder a file goes into. Each new one is made in a folder that is held in place."""
    if q.parent.is_dir():
        return
    _parents(q.parent)
    with holding(q.parent.parent):
        q.parent.mkdir(exist_ok=True)


_changing = threading.RLock()


def one_at_a_time(fn: Callable) -> Callable:
    """Agents work side by side. A change that reads a file first must not miss what another one writes in between."""
    @functools.wraps(fn)
    def held(*args, **kwargs):
        with _changing:
            return fn(*args, **kwargs)
    return held


def _fill(fd: int, data: bytes) -> None:
    """New content for an open file. The old one comes back when it can't be written completely, for example on a full disk."""
    with os.fdopen(os.dup(fd), "r+b") as f:
        old = f.read()
        try:
            if len(data) > len(old):
                f.truncate(len(data))       # takes the room first, while the old text is still there
            f.seek(0)
            f.write(data)
            f.truncate(len(data))
            f.flush()
        except OSError:
            f.seek(0)
            f.write(old)
            f.truncate(len(old))
            f.flush()
            raise


def write_bytes(p: str | Path, data: bytes) -> None:
    """Write a file whose place is checked again on the open file itself, before the first byte changes."""
    q = check(p)
    _parents(q)
    with holding(q.parent):
        if check(p) != q:
            raise Refused(f"{p} changed while it was being written, so nothing was changed.")
        fresh = not q.exists()
        if not fresh and q.stat().st_nlink > 1:
            # The same file under a second name, which can be anywhere on the drive. A new file here leaves the other one as it is.
            if not os.access(q, os.W_OK):
                raise PermissionError(13, "The file is write-protected", str(q))
            new = q.with_name(f"{q.name[:80]}.{uuid.uuid4().hex[:8]}.tmp")
            try:
                new.write_bytes(data)
                shutil.copymode(q, new)
                os.replace(new, q)
            finally:
                new.unlink(missing_ok=True)
            return
        done = False
        fd = os.open(q, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0))
        try:
            if WIN:
                import msvcrt

                at = _final(msvcrt.get_osfhandle(fd))
                if at and os.path.normcase(at) != os.path.normcase(str(q)):
                    raise Refused(f"{p} leads to {at} now, so nothing was changed.")
            _fill(fd, data)
            done = True
        finally:
            os.close(fd)
            if fresh and not done:
                q.unlink(missing_ok=True)


def move(source: str | Path, destination: str | Path) -> Path:
    src, dst = check(source, itself=True), check(destination)
    if os.path.lexists(dst):
        raise Refused(f"{dst} is there already.")
    if src.is_dir() and src.stat().st_dev != _holder(dst).stat().st_dev and has_links(src):
        raise Refused(f"{src} has links to other places in it, so it can't be moved to another drive safely.")
    _parents(dst)
    with holding(src.parent, dst.parent):
        if check(source, itself=True) != src or check(destination) != dst:
            raise Refused(f"{source} changed while it was being moved, so nothing was moved.")
        return Path(shutil.move(str(src), str(dst)))


def copy(source: str | Path, destination: str | Path) -> None:
    src, dst = real(source), check(destination)
    why = never(src, change=False)
    if why:
        raise Refused(why)
    _parents(dst)
    with holding(dst.parent):
        if real(source) != src or check(destination) != dst or os.path.lexists(dst):
            raise Refused(f"{destination} changed while the copy was being made, so nothing was copied.")
        shutil.copy2(src, dst)


# ------------------------------------------------------------------ nothing is deleted for good
def has_links(folder: Path) -> bool:
    for base, dirs, names in os.walk(folder):
        if any(is_link(Path(base) / n) for n in [*dirs, *names]):
            return True
        dirs[:] = [d for d in dirs if not is_link(Path(base) / d)]
    return False


def bin_works(p: Path, size: int) -> str:
    """Why the Recycle Bin would not keep this, or ""."""
    if not WIN:
        return "there is no Recycle Bin here"
    if p.drive.startswith("\\\\") or _k32.GetDriveTypeW(p.anchor) != 3:
        return "it is on a network or removable drive, which has no Recycle Bin"
    import winreg

    def value(root, key: str, name: str) -> Any:
        try:
            with winreg.OpenKey(root, key) as k:
                return winreg.QueryValueEx(k, name)[0]
        except OSError:
            return None
    policy = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"
    if value(winreg.HKEY_CURRENT_USER, policy, "NoRecycleFiles") or value(winreg.HKEY_LOCAL_MACHINE, policy, "NoRecycleFiles"):
        return "the Recycle Bin is switched off"
    buf = ctypes.create_unicode_buffer(60)
    if not _k32.GetVolumeNameForVolumeMountPointW(p.anchor, buf, 60):
        return "this drive has no Recycle Bin"
    key = rf"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume\{buf.value[buf.value.find('{'):].rstrip(chr(92))}"
    if value(winreg.HKEY_CURRENT_USER, key, "NukeOnDelete"):
        return "the Recycle Bin is switched off for this drive"
    room = value(winreg.HKEY_CURRENT_USER, key, "MaxCapacity")
    if room is None:
        return "this drive's Recycle Bin can't be checked"
    return "it is too big for the Recycle Bin" if size > int(room) * 1024 * 1024 else ""


def _undo_dir() -> Path:
    from openpronto.safety.safety_gate import gate

    return gate.undo_mgr.undo_dir


def how_kept(p: Path) -> tuple[str, str]:
    """("move" | "copy" | "bin", "") for how a deleted thing is kept, or ("", why it can't be)."""
    store = _undo_dir()
    try:
        if p.stat().st_dev == store.stat().st_dev:
            return "move", ""
        _files, size, whole = amount([p])
        if whole and size <= min(KEEP_COPY, shutil.disk_usage(store).free // 2) and not (p.is_dir() and has_links(p)):
            return "copy", ""
        why = bin_works(p, size) if whole else "it is too big to measure"
        return ("bin", "") if not why else ("", why)
    except OSError as e:
        return "", f"it can't be read ({e})"


def recycle(p: Path) -> None:
    """Windows' own delete with "allow undo". Raises OSError when it did not happen."""
    class Op(ctypes.Structure):
        _fields_ = [("hwnd", _w.HWND), ("wFunc", _w.UINT), ("pFrom", _w.LPCWSTR), ("pTo", _w.LPCWSTR), ("fFlags", ctypes.c_ushort),
                    ("fAnyOperationsAborted", _w.BOOL), ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", _w.LPCWSTR)]
        _pack_ = 1 if ctypes.sizeof(ctypes.c_void_p) == 4 else 8

    names = ctypes.create_unicode_buffer(str(p) + "\0")
    op = Op(None, 3, ctypes.cast(names, _w.LPCWSTR), None, 0x40 | 0x10 | 0x4 | 0x400 | 0x4000, False, None, None)    # allow undo, no questions, silent, no error box, warn if it can't be kept
    code = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if code or op.fAnyOperationsAborted or os.path.lexists(p):
        raise OSError(f"Windows did not move {p} to the Recycle Bin (code {code})")


def _clear(p: Path) -> None:
    """Remove what is in the undo store already, write-protected files too."""
    def writable(fn: Callable, path: str, _why: Any) -> None:
        os.chmod(path, stat.S_IWRITE)
        fn(path)
    try:
        if p.is_dir():
            shutil.rmtree(p, onerror=writable)
        else:
            os.chmod(p, stat.S_IWRITE)
            p.unlink()
    except OSError as e:
        log.warning("%s is in the undo store, and the rest of it could not be removed: %s", p, e)


def discard(p: str | Path, action: str = "delete_path") -> str:
    """Take a file or folder away and keep it. Returns the undo entry's id, or "" when it is in the Recycle Bin or was not kept."""
    from openpronto.safety.safety_gate import gate

    q = check(p, itself=True)
    if is_link(q):
        raise Refused(f"{q} is a link to another place. Pronto doesn't delete links.")
    how, why = how_kept(q)
    now = _permit.get()
    if not how and not (now and now.unkept):
        raise Refused(f"Nothing was deleted, because Pronto can't keep a copy: {why}.")
    with holding(q.parent):
        if check(p, itself=True) != q or is_link(q):
            raise Refused(f"{p} changed while it was being deleted, so nothing was deleted.")
        if how in ("move", "copy"):
            op_id = uuid.uuid4().hex[:12]
            name = q.name if len(q.name) <= 100 else q.stem[:80] + q.suffix[:15]
            kept = _undo_dir() / op_id / "backup" / name
            kept.parent.mkdir(parents=True, exist_ok=True)
            if how == "move":
                os.rename(q, kept)
            else:
                before = amount([q], 600)
                try:
                    (shutil.copytree if q.is_dir() else shutil.copy2)(q, kept)
                    if amount([kept], 600) != before:
                        raise OSError(f"{q} could not be copied to the undo store completely, so it was not deleted")
                    going = q.with_name(f"{q.name[:80]}.{op_id}.tmp")
                    os.rename(q, going)             # all of it or nothing: Windows refuses this while a file in it is in use
                except OSError:
                    shutil.rmtree(kept.parent.parent, ignore_errors=True)
                    raise
            try:
                gate.undo_mgr.kept(op_id, action, q, kept)
            except Exception:
                os.rename(kept if how == "move" else going, q)      # without its entry nobody would find it again
                raise
            if how == "copy":
                _clear(going)
            return op_id
        if how == "bin":
            recycle(q)
        elif q.is_dir():
            shutil.rmtree(q)            # the user read "gone for good" and said yes
        else:
            q.unlink()
    return ""


# ------------------------------------------------------------------ commands
_DISK = re.compile(r"\bformat(?:\.com)?\s+[\"']?[a-z]:|\b(?:format-volume|diskpart|clear-disk|initialize-disk|remove-partition|set-partition|new-partition|resize-partition|remove-volume|remove-physicaldisk|"
                   r"reset-physicaldisk|mkfs\w*|bcdedit|bcdboot|bootrec|manage-bde|sdelete(?:64)?)\b|\bcipher(?:\.exe)?\s+/w|\\\\\.\\(?:physicaldrive|[a-z]:)|\bdd(?:\.exe)?\s+[^\n]*\bof=", re.I)
_BACKUPS = re.compile(r"\bvssadmin\b[^\n]*\b(?:delete|resize)\b|\bshadowcopy\b[^\n]*\bdelete\b|win32_shadowcopy|\bwbadmin\b[^\n]*\bdelete\b|\bdisable-computerrestore\b|\bdiskshadow\b|\breagentc\b[^\n]*/disable|"
                      r"\bfsutil\s+usn\s+deletejournal\b|\bwevtutil(?:\.exe)?\s+(?:cl|clear-log)\b|\b(?:clear|remove)-eventlog\b", re.I)
_SHIELD = re.compile(r"\b(?:set|add|remove)-mppreference\b|\bmpcmdrun\b[^\n]*-(?:remove|restore)|\b(?:sc(?:\.exe)?|net1?|stop-service|set-service)\b[^\n]*\b(?:windefend|wdnissvc|sense|wscsvc|mpssvc|securityhealthservice)\b|"
                     r"\badvfirewall\b[^\n]*\boff\b|\bset-netfirewallprofile\b|\bdisablerealtimemonitoring\b|\bdisableantispyware\b|\bset-executionpolicy\b|\benablelua\b", re.I)
_HIDDEN = re.compile(r"\b(?:powershell|pwsh)(?:\.exe)?\b[^\n;|]*?\s[-/\u2013]e(?:c|nc?|nco\w*)?\s+[\"']?[a-z0-9+/=]{8,}|[\s\"'][-/]e(?:c|nc\w*)\s+[\"']?[a-z0-9+/=]{12,}|\bfrombase64string\b|\[(?:system\.)?(?:management\.automation\.)?scriptblock\]|"
                     r"(?<![\w-])(?:iex|invoke-expression)(?![\w-])|\.invoke(?:script|command)?\s*\(|\bexecutioncontext\b|[&.]\s*\(\s*(?:[\"'(\[$]|gcm\b|get-command\b|gal\b|get-alias\b)|&\s*\"[^\"\n]*\$\(|(?:^|[;|({\n&])\s*&\s*\$|\[char(?:\[\])?\]\s*[\d(\"']|"
                     r"(?<![\w-])(?:set-alias|new-alias|sal|nal|get-alias)(?![\w-])|\bget-command\s[^\n;|]*[*?\[]|\bgcm\s[^\n;|]*[*?\[]|\bcall\s+%|%\w+:~|\badd-type\b|\bdllimport\b|\bcertutil\b[^\n]*-decode", re.I)
_DELETES_TOO = re.compile(r"(?:%|\bforeach(?:-object)?)\s+(?:-membername\s+)?[\"']?(?:delete\b|(?=[a-z*?]*[*?])[a-z*?]+(?=[\"'\s;|)}]|$))|\.\s*[\"']?delete\w*[\"']?\s*\(|\.rm\s*\(|-methodname\s+[\"']?delete\b|\b(?:wsl|bash|sh|busybox)(?:\.exe)?\s[^\n;|]*\b(?:rm|unlink|shred)\s|"
                           r"\brclone\s+(?:purge|delete\w*|sync|move)\b|\bfrom\s+(?:os|shutil)\s+import\b[^\n]*(?:\b(?:remove|unlink|rmdir|removedirs|rmtree)\b|\*)|\bwmic\b[^\n]*\sdelete\b|"
                           r"\bremove-(?:ciminstance|wmiobject)\b|\brsync\b[^\n;|&]*\s--(?:delete|remove-source)|\btar(?:\.exe)?\b[^\n;|&]*\s--remove-files|\b7z\w*(?:\.exe)?\b[^\n;|&]*\s-sdel\b", re.I)
_BIN = re.compile(r"\bclear-recyclebin\b|\$recycle\.bin|\bshemptyrecyclebin\b|\bnamespace\(\s*(?:10|0xa)\s*\)|\bemptyrecyclebin\b", re.I)
_STARTS_ALONE = re.compile(r"\bschtasks(?:\.exe)?\b[^\n]*/(?:create|change|delete|run)\b|\b(?:register|set|unregister|start|enable|disable)-scheduled(?:task|job)\b|\bnew-scheduledtask\w*|\bcurrentversion\\(?:run|runonce|policies\\explorer\\run)\b|"
                           r"\bshell:(?:common )?startup\b|\\programs\\startup\b|\$profile\b|\b(?:new|set|remove)-service\b|\bsc(?:\.exe)?\s+(?:create|config|delete)\b|__eventfilter|\bregister-wmievent\b|\bwinlogon\b|"
                           r"\bimage file execution options\b|(?:^|[;&|\n])\s*at(?:\.exe)?\s+\d+:\d+", re.I)
_FETCHES = re.compile(r"(?<![\w-])(?:iwr|irm|invoke-webrequest|invoke-restmethod|wget|curl(?:\.exe)?|start-bitstransfer|bitsadmin|download(?:string|file|data)|net\.webclient|httpclient)(?![\w-])|\bcertutil\b[^\n]*-urlcache", re.I)
_THEN_RUNS = re.compile(r"\|\s*(?:&\s*)?[\"']?(?:sh|bash|zsh|python[\d.]*|py|node|cmd|powershell|pwsh)(?:\.exe)?\b|(?<![\w-])(?:start-process|saps|invoke-item|ii|msiexec|rundll32|regsvr32|mshta)(?![\w-])|\s-file\s|(?:^|[;&|\n])\s*start\s|"
                        r"[;&\n]\s*&?\s*[\"']?[^\s\"';|&]*\.(?:exe|msi|bat|cmd|ps1|vbs|js|scr)\b", re.I)
_PROXY = re.compile(r"\b(?:mshta|regsvr32|rundll32|wscript|cscript)(?:\.exe)?\b[^\n]*(?:https?:|javascript:|vbscript:)", re.I)
_REGISTRY = re.compile(r"\breg(?:\.exe)?\s+(?:add|delete|import|copy|load|restore)\b|\b(?:new|set|remove|clear|rename)-itemproperty\b|\bhk(?:lm|cu|cr|u):|\bregedit\b|\bhkey_", re.I)
_RIGHTS = re.compile(r"\b(?:icacls|takeown|cacls|set-acl|attrib|runas|new-localuser|add-localgroupmember|set-localuser|net1?\s+(?:user|localgroup))\b|-verb\s+runas\b", re.I)
_POWER = re.compile(r"\b(?:shutdown|restart-computer|stop-computer|logoff)\b", re.I)
_KILLS = re.compile(r"\b(?:stop-process|taskkill|spps|stop-service)\b|(?<![\w-])kill(?![\w-])", re.I)
_WRITES = re.compile(r"\b(?:set-content|add-content|out-file|tee-object|new-item|move-item|rename-item|copy-item|robocopy|xcopy|expand-archive|compress-archive|export-\w+|writealltext|writeallbytes|writealllines|"
                     r"appendalltext|streamwriter|moveto|copyto|mklink|fsutil|tar|unzip|7z)\b|(?:^|[;|&({\n])\s*(?:mv|mi|move|ren|rni|copy|cp|cpi|ni|md|mkdir|sc|ac|tee|touch|ln)\s|::(?:move|copy|replace|create|open|openwrite|createdirectory)\s*\(", re.I)
_SCRIPT = re.compile(r"\.(?:ps1|bat|cmd|vbs|js|mjs|py|sh|exe|msi)\b|\b(?:npm|npx|yarn|pnpm|make|gradle|mvn|dotnet|cargo|pip|poetry|uv|docker)\b", re.I)
_NOT_A_FILE = re.compile(r"(?<![\w-])(?:remove-item|ri|rm|del|erase|clear-item)\s+(?:-\w+\s+)*[\"']?(?:env|variable|function|alias):[^\s;|&]*", re.I)
_ALL_OF_IT = re.compile(r"(?:^|[\s\"'\\/])\.git(?=[\s\"'\\/;|]|$)|(?:^|[\s\"'])(?:\.[\\/])?\*(?:\.\*)?(?=[\s\"';|]|$)", re.I)
_GIT_LOSES = re.compile(r"\bgit(?:\.exe)?\b", re.I)


# PowerShell takes these for ordinary quotes, dashes and line breaks.
_LIKE_PLAIN = str.maketrans({**dict.fromkeys("\u201c\u201d\u201e", '"'), **dict.fromkeys("\u2018\u2019\u201a\u201b", "'"), **dict.fromkeys("\u2013\u2014\u2015", "-"), "\r": "\n", "\u0085": "\n"})


def _bare(cmd: str) -> str:
    """As the shell reads it: without the marks it ignores inside a word, and without quotes in the middle of one: r`m, d^el and re''move."""
    cmd = cmd.translate(_LIKE_PLAIN)
    cmd = re.sub(r"[`^](?=[\w-])", "", cmd)
    return re.sub(r"(?<=\w)(?:''|\"\")(?=\w)", "", cmd)


def _places(cmd: str, cwd: Path) -> list[tuple[str, bool]]:
    """(path, it is the program being started) for everything in a command that looks like a place."""
    def env(m: re.Match) -> str:
        name = m.group(1) or m.group(2)
        return os.environ.get(name, m.group(0))
    text = re.sub(r"\$\{?env:(\w+(?:\(x86\))?)\}?|%(\w+(?:\(x86\))?)%", env, cmd, flags=re.I)
    text = re.sub(r"\$(?:home|\{home\})(?!\w)", lambda _m: str(Path.home()), text, flags=re.I)
    text = re.sub(r"\$(?:pwd|psscriptroot)(?:\.path)?(?!\w)", lambda _m: str(cwd), text, flags=re.I)
    found: dict[str, bool] = {}
    for m in re.finditer(r"\"([^\"\n]*)\"|'([^'\n]*)'|([^\s\"'|;&<>(),{}\[\]]+)", text):
        word = next(g for g in m.groups() if g is not None) if any(g is not None for g in m.groups()) else ""
        word = re.sub(r"^-{1,2}[\w-]+[:=](?=.)|^file:/{2,3}", "", word)
        starts = bool(re.search(r"(?:^|[;&|({\n])\s*[&.]?\s*$", text[:m.start()]))
        if re.match(r"[\w+.-]{2,}:(?!$)", word) or re.fullmatch(r"/\w{1,12}(?::\S*)?|[\d./]+|/+|\\+", word) and not re.fullmatch(r"\.\.?(?:[\\/]\.\.?)*[\\/]?", word):
            continue                # a web address, a registry path, a switch or a fraction
        if re.match(r"[A-Za-z]:[\\/]?|~(?:$|[\\/])|\.\.?(?:$|[\\/])", word) or re.search(r"[\\/]", word) and not re.search(r"[\n]", word) and len(word) < 400:
            if not (re.search(r"\s", word) and re.search(r"(?<=\s)[A-Za-z]:[\\/]", word)):
                found.setdefault(word, starts)
    for m in re.finditer(r"(?<![\w])[A-Za-z]:[\\/][^\s\"'|;&<>*?()]*", text):       # inside a longer quoted text, as in cmd /c "del C:\x"
        found.setdefault(m.group(0), False)
    return list(found.items())


def command(cmd: str, cwd: str | Path | None = None, project: Path | None = None) -> tuple[str, list[str]]:
    """(why a command is refused or "", what it does in plain words). ``project``: a folder in which it may delete, because that is kept for undo.

    It reads the command, not the programs a command starts, so it lowers the risk of an approved command and does not remove it."""
    if len(cmd) > 20_000:
        return "That command is too long to check. Use shorter steps.", []
    if hidden_marks(cmd):
        return "Pronto doesn't run this command. It has characters in it that nobody can see, or that change the order of the text on the screen. Write it without them.", []
    from openpronto.tools import pc_tools
    from openpronto.safety.safety_gate import _DELETES

    text = _bare(cmd)
    for rx, why in ((_DISK, "It changes or erases a whole disk."), (_BACKUPS, "It removes backups, restore points or logs that Windows keeps for you."),
                    (_SHIELD, "It switches off a protection of Windows."), (_HIDDEN, "It hides what it really runs. Write the commands out plainly."),
                    (_BIN, "It empties the Recycle Bin."), (_STARTS_ALONE, "It changes what starts by itself, such as scheduled tasks, services or startup programs."),
                    (_PROXY, "It runs code straight from the web."), (_IN_COMMAND, "It touches saved passwords or keys.")):
        if rx.search(text):
            return f"Pronto doesn't run this command. {why} If you want it, run it yourself.", []
    if _FETCHES.search(text) and _THEN_RUNS.search(text):
        return "Pronto doesn't run this command. It downloads something and runs it straight away. If you want it, run it yourself.", []
    try:
        base = real(pc_tools._path(str(cwd))) if cwd else Path(project or workspace())
    except (Refused, OSError, ValueError) as e:
        return str(e), []
    no_files = _NOT_A_FILE.sub(" ", text)
    deletes = bool(_DELETES.search(no_files) or _DELETES_TOO.search(no_files))
    quiet = re.sub(r"\d?>\s*(?:&\d|\$null\b|nul\b|/dev/null)", " ", re.sub(r"=>|->|\s-gt\s", " ", text), flags=re.I)
    writes = bool(_WRITES.search(quiet)) or ">" in re.sub(r"\"[^\"]*\"|'[^']*'", " ", quiet)
    away: list[str] = []
    named: list[Path] = []
    unsure = False
    for word, starts in _places(text, base):
        if network(word, "") and re.match(r"[\\/]{2}", word):
            away.append(word)
            continue
        try:
            raw = re.sub(r"[\\/][^\\/]*[*?].*$", "", word) if re.search(r"[*?]", word) else word
            p = Path(os.path.expanduser(raw or "."))
            q = real(p if p.is_absolute() else base / p)
        except (Refused, OSError, ValueError):
            unsure = True
            continue
        named.append(q)
        program = starts and q.suffix.lower() in (".exe", ".com", ".cmd", ".bat")
        no = never(q, change=(writes or deletes) and not program, whole=deletes and not program)
        if no and not (project and within(q, project)):
            return f"Pronto doesn't run this command. {no}", []
        if not program and not on_list(q) and not (project and within(q, project)):
            away.append(str(q))
    if project and deletes and (_ALL_OF_IT.search(no_files) or any(q == project for q in named)):
        return "Pronto doesn't run this command. It deletes the whole project, or Git's own files. Name the files plainly, or use delete_file.", []
    if deletes and not (project and not away and not unsure and not re.search(r"\$(?!(?:_|null|true|false|pwd|home|psscriptroot|env:\w+)\b|\?)|%\w+%", no_files, re.I)):
        if project:
            return "Pronto doesn't run this command. It deletes, and it isn't certain that it stays in the project folder. Use delete_file, or name the files plainly.", []
        return ("Pronto doesn't run this command. It deletes for good, without the Recycle Bin and without undo. Use delete_path, which keeps what it deletes."
                + (" For Git, run it yourself." if _GIT_LOSES.search(text) else "")), []
    notes = []
    for there, note in ((deletes, "It deletes files, or throws away changes that were not committed."),
                        (writes, "It writes, moves or copies files. Pronto can't keep the old version of each of them."),
                        (_REGISTRY.search(text), "It changes settings in the Windows registry."), (_RIGHTS.search(text), "It changes who may use files, or asks for administrator rights."),
                        (_POWER.search(text), "It shuts down, restarts or signs out this PC."), (_KILLS.search(text), "It ends running programs. Work that isn't saved is lost."),
                        (_FETCHES.search(text), "It connects to the internet."), (_SCRIPT.search(text), "It starts another program or script. Pronto didn't check what that does."),
                        (away, "It names places outside the folders you allowed: " + ", ".join(dict.fromkeys(away[:4])))):
        if there:
            notes.append(note)
    return "", [*notes, "A command runs with your own rights, and Pronto can't undo what it does."]


# ------------------------------------------------------------------ for the page in Settings
def _shown(p: str | Path) -> str:
    home = str(Path.home())
    return str(p).replace(home, "~", 1) if within(p, home) else str(p)


def rules() -> list[tuple[str, str]]:
    """(title, sentence) for each thing that is allowed or refused now. Made from the values the checks above use."""
    from openpronto.safety import net_policy
    from openpronto.coder import sandbox

    rows = folders()
    free, look = [f for f in rows if f["change"]], [f for f in rows if not f["change"]]
    system = sorted({z.what for z in zones() if not z.secret})
    secret = sorted({z.what for z in zones() if z.secret})
    may = net_policy.refuse_program("a PowerShell command") == ""
    return [
        ("Change files without asking", f"In its workspace ({_shown(workspace())})" + (", " + ", ".join(_shown(f["path"]) for f in free) if free else "")
         + ". Replacing a whole file, moving a folder or more than " + f"{MANY} files, and deleting still ask."),
        ("Look without asking", ", ".join(_shown(p) for p in [documents_dir(), *(f["path"] for f in look)]) + ", and any file or folder you name in your request."),
        ("Everywhere else", "Pronto asks first. Your yes counts once, for the place that is shown. If the place changes in between, nothing happens."),
        ("Never", "Even with your yes, Pronto's file tools don't change: " + "; ".join([*system, *secret]) + "; other accounts on this PC; what is inside a project's .git folder."),
        ("Never opened", "; ".join(secret)[:1].upper() + "; ".join(secret)[1:] + "; files that hold keys, such as id_rsa or .kdbx."),
        ("Deleting", f"Always asks, unless you turn on Autopilot. What is deleted goes to Pronto's undo store, or to the Recycle Bin when it is over {KEEP_COPY // 1_000_000} MB on another drive. If neither works, the question says so."),
        ("Commands", ("Each command asks. Commands that delete files, erase disks, remove backups, switch off protection, hide what they run or start things by themselves are refused. "
                      "The check reads the text of a command, so a command can be written to get around it. "
                      "An approved command runs with your own rights, and Pronto can't hold it to these folders.") if may else "Switched off while Pronto is offline."),
        ("Code Pronto writes", "Runs in a Windows sandbox without internet and without your files." if sandbox.available() else "Isn't run, because this PC has no sandbox for it."),
        ("Routines", "Work only in the folders on this list, and never delete."),
        ("Connected tools", "Ask before they change something. A server you add yourself is a program with your rights, and Pronto checks only the paths it hands over."),
    ]
