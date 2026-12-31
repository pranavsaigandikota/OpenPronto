"""Pronto in a terminal: ``openpronto ask "..."``, ``do``, ``code``, ``chat`` and the smaller commands. See docs/TERMINAL.md.

There is no second agent here. The answers come from the window's own loop (``WorkspaceWindow._stream`` and ``_run_coder``),
driven by a small stand-in for the window, the way the benchmarks do it. What the window shows in a dialog is asked here.

Answers go to stdout and everything else to stderr. A step that needs approval is refused when nobody can answer. Heavy modules
are imported inside the functions, so ``--version`` and ``--help`` stay fast.
"""
from __future__ import annotations

import argparse
import errno
import json
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parents[1]
OK, FAILED, USAGE, NO_MODEL, NOT_APPROVED, STOPPED = 0, 1, 2, 3, 4, 130
CHAT_KEY = "bot:terminal"
CODER_KEY = "bot:coder"
INSTANCE_NAME = "OpenPronto-JARVIS"         # the open window's name, as in main.py
REGISTRY = "https://registry.ollama.ai"
MOST_PIPED = 20_000                         # characters of one file or of piped text, as for a file attached in the window
MOST_READ = 20_000_000                      # bytes read from a pipe
KEEP_CHATS = 30
HOME_FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures")


class Problem(Exception):
    """Something the user can fix, with the exit code for it."""

    def __init__(self, text: str, code: int = FAILED) -> None:
        super().__init__(text)
        self.code = code


# ------------------------------------------------------------------ text for a terminal
_ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*(?:[@-~]|\Z)|[\]PX^_][^\x07\x1b]*(?:\x07|\x1b\\|\x1b?\Z)|[ -/]*(?:[0-~]|\Z))|\x9b[0-?]*[ -/]*(?:[@-~]|\Z)")
# Control characters, and marks that turn text around, so that a name can't look like another one.
_CONTROLS = re.compile("[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f-\\x9f\\u061c\\u200e\\u200f\\u202a-\\u202e\\u2066-\\u2069]")


def clean(text: Any, mark: str = "") -> str:
    """``text`` without anything that moves the cursor, recolours or reorders the screen. ``mark`` stands where something was taken out."""
    text = _ESCAPES.sub(mark, str(text)).replace("\r\n", "\n")
    return _CONTROLS.sub(mark, re.sub(r"\r\Z", "", text).replace("\r", "\n"))


def one_line(text: Any) -> str:
    return " ".join(clean(text).split())


def _console_mode(stream: Any) -> tuple[Any, Any, int] | None:
    """(kernel32, handle, mode) of a Windows console, or None when the stream is a file, a pipe or NUL."""
    import ctypes
    import msvcrt

    kernel, mode = ctypes.WinDLL("kernel32"), ctypes.c_ulong()
    handle = ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
    return (kernel, handle, mode.value) if kernel.GetConsoleMode(handle, ctypes.byref(mode)) else None


def is_console(stream: Any) -> bool:
    """A person is at this end. ``isatty`` is also true for NUL on Windows, where nobody would see a question."""
    try:
        return bool(stream.isatty()) and (os.name != "nt" or _console_mode(stream) is not None)
    except (AttributeError, OSError, ValueError):
        return False


def someone_is_there() -> bool:
    """Whether a question would be seen and could be answered."""
    return is_console(sys.stdin) and is_console(sys.stderr)


def paint(text: str, code: str, stream: Any) -> str:
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb" or not is_console(stream):
        return text
    if os.name == "nt":             # older console windows show the codes as text until this is on
        found = _console_mode(stream)
        if not found or not found[0].SetConsoleMode(found[1], found[2] | 4):
            return text
    return f"\x1b[{code}m{text}\x1b[0m"


def note(text: str, code: str = "2") -> None:
    """Progress and remarks, on stderr."""
    print(paint(clean(text), code, sys.stderr), file=sys.stderr, flush=True)


def out(text: str = "", end: str = "\n") -> None:
    try:
        print(text, end=end, flush=True)
    except OSError as e:
        if e.errno in (errno.EINVAL, errno.EPIPE):      # Windows says "invalid argument" when the reader of a pipe is gone
            raise BrokenPipeError from e
        raise


def _utf8() -> None:
    """A console gets any letter whatever its code page is. Files and pipes get UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            if os.environ.get("PYTHONIOENCODING"):
                stream.reconfigure(errors="replace")
            else:
                stream.reconfigure(encoding="utf-8", errors="replace")


def _decode(raw: bytes) -> str:
    """Text from a pipe or a file: UTF-16 with its mark, else UTF-8, else the Windows code page."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("mbcs" if os.name == "nt" else "latin-1", "replace")


def shorten(text: str, name: str, most: int = MOST_PIPED) -> str:
    """The start and the end, because the last lines of a log are often the ones that matter."""
    if len(text) <= most:
        return text
    note(f"{name} has {len(text):,} characters. Pronto gets the first and last {most // 2:,}.")
    return f"{text[:most // 2]}\n[... {len(text) - most:,} characters left out ...]\n{text[-(most // 2):]}"


def piped_text() -> str:
    """What another command sent, or "" at a keyboard."""
    if sys.stdin is None or is_console(sys.stdin):
        return ""
    waiting = threading.Timer(2, note, ("Waiting for text from the pipe. If there is none, add --no-input.",))
    waiting.daemon = True
    waiting.start()
    try:
        raw = getattr(sys.stdin, "buffer", sys.stdin).read(MOST_READ)
    finally:
        waiting.cancel()
    return raw if isinstance(raw, str) else _decode(raw)


# ------------------------------------------------------------------ questions
def _forget_typed_ahead() -> None:
    """Keys pressed before the question was on the screen, or the rest of a pasted text, are not an answer to it."""
    if os.name == "nt":
        import msvcrt

        while msvcrt.kbhit():
            msvcrt.getwch()
    else:
        import termios

        termios.tcflush(sys.stdin, termios.TCIFLUSH)


def read_answer(prompt: str) -> str:
    """One typed line. "" when the input ends, which counts as no."""
    _forget_typed_ahead()
    print(prompt, end="", file=sys.stderr, flush=True)
    line = sys.stdin.readline()
    if not line:
        time.sleep(0.1)         # on Windows, Ctrl+C ends the line first and arrives a moment later
    return line.strip()


def confirm(question: str) -> bool:
    """Yes only when somebody typed it."""
    if not someone_is_there():
        note(f"{question}\nNobody can answer here, so the answer is no.")
        return False
    print(clean(question, "\ufffd"), file=sys.stderr)
    return read_answer("Type y for yes. Enter means no: ").lower() in ("y", "yes")


def ask_approval(who: str, action: str, most: int = 30) -> str:
    """"once", "all" or "deny" for one step, after showing exactly what it will do."""
    from openpronto.safety import file_guard

    lines = file_guard.shown(clean(action, "\ufffd")).split("\n")
    print("\n" + paint(f"{one_line(who)} wants to do this:", "1;33", sys.stderr), file=sys.stderr)
    # Every line is set in, so text inside the step can't pass for a question from Pronto.
    print("\n".join(f"  | {line}" for line in lines[:most]), file=sys.stderr)
    hidden = len(lines) - most
    if hidden > 0 and getattr(action, "note", ""):          # how much is deleted, or that it can't be undone, is never the part that is left out
        print("\n".join(f"  | {line}" for line in clean(action.note, "\ufffd").split("\n")), file=sys.stderr)
    more = {"change": "a = yes to more file changes in the same folder, ", "send": "a = yes to more words sent out in this task, ",
            "repeat": "a = yes to this exact command until the job ends, "}.get(getattr(action, "kind", "change"), "")
    if hidden > 0:
        print(f"  {hidden} more line{'s' if hidden != 1 else ''}. Type v to see everything.", file=sys.stderr)
    while True:
        said = read_answer(f"Allow it? y = yes, {more}Enter = no: ").lower()
        if said == "v" and hidden > 0:
            print("\n".join(f"  | {line}" for line in lines[most:]), file=sys.stderr)
            hidden = 0
            continue
        return "once" if said in ("y", "yes") else "all" if more and said in ("a", "all") else "deny"


# Nobody refused the command, there was only nobody to ask. The model gave the whole job up all the same.
NO_COMMANDS = ("Nobody is here to approve commands, so none will run. The rest of the job can still be done with the other tools: read_file and search_text to look, "
               "run_code to count, calculate or compare lists if you have it, write_file, move_path and copy_path to change files.")


_NAMES_A_COMMAND = re.compile(r"\b(?:commands?|power ?shell|terminal|cmd|run|install|execute|script|git|winget|pip|npm)\b", re.I)


# ------------------------------------------------------------------ --allow-changes-in
_FILE_STEPS = frozenset({"write_file", "append_text", "edit_file", "set_value", "make_folder", "move_path", "copy_path", "delete_path"})


def folder_to_allow(raw: str) -> Path | None:
    """The folder of ``--allow-changes-in``. A drive, the whole user folder and Windows folders are refused."""
    from openpronto.coder import coder

    if not raw:
        return None
    folder = Path(raw).expanduser()
    if str(folder).startswith(("\\\\", "//")):
        raise Problem("--allow-changes-in needs a folder on this PC, not a network path.", USAGE)
    if not folder.is_dir():
        raise Problem(f"That folder doesn't exist: {folder}", USAGE)
    folder, home = Path(os.path.realpath(folder)), Path(os.path.realpath(Path.home()))
    if coder.not_a_project(folder) and folder not in {home / n for n in HOME_FOLDERS}:
        raise Problem("--allow-changes-in needs one folder, not a drive, your whole user folder or a Windows folder.", USAGE)
    if any(folder.is_relative_to(own) for own in _own_folders()):
        raise Problem("--allow-changes-in can't be Pronto's own folder.", USAGE)
    return folder


def _own_folders() -> list[Path]:
    """Pronto's program and its data. A change there could switch off the questions."""
    from openpronto.config import DATA_DIR

    return [Path(os.path.realpath(p)) for p in (HERE, DATA_DIR)]


def _inside(p: Path, folder: Path, itself: bool = False) -> bool:
    """``p`` is in ``folder``, also after following ``..`` and links."""
    raw = str(p)
    # Windows reads "a.txt.", "a.txt " and "a.txt::$DATA" as a.txt, and \\?\ switches these rules off.
    if raw.startswith(("\\\\", "//")) or os.name == "nt" and (":" in raw[2:] or any(part not in (".", "..") and part != part.rstrip(". ") for part in p.parts[1:])):
        return False
    try:
        real = Path(os.path.realpath(p))
        if real == folder:
            return itself
        # A second name for a file that also lives elsewhere: a change here would change it there.
        return real.is_relative_to(folder) and not any(real.is_relative_to(own) for own in _own_folders()) and not (real.is_file() and real.stat().st_nlink > 1)
    except (OSError, ValueError):
        return False


def covered(name: str, args: dict, folder: Path | None) -> bool:
    """Whether ``--allow-changes-in`` answers for this step: a file change where every file it touches is in that folder."""
    from openpronto.tools import pc_tools

    if folder is None or name not in _FILE_STEPS:
        return False
    for key in ("source", "destination") if name in ("move_path", "copy_path") else ("path",):
        raw = args.get(key)
        if not isinstance(raw, str) or not raw.strip():
            return False
        for one in pc_tools._several(raw) if key == "source" or name == "delete_path" else [raw]:
            p = pc_tools._path(one)
            if name == "copy_path" and key == "source" and str(p).lower() in pc_tools._results:
                continue                    # Pronto's own code made it for this job
            if name == "delete_path" and p.is_dir():
                return False                # a whole folder is always asked, as in the window
            group = name == "edit_file" and pc_tools._is_group(p)
            touched = pc_tools._files_containing(p, str(args.get("old_text") or "")) if group else pc_tools._matches(p) or []
            if not _inside(p, folder, itself=key == "destination" or group) or not all(_inside(t, folder) for t in touched):
                return False
    return True


# ------------------------------------------------------------------ what is kept in data/terminal
def _store() -> Path:
    from openpronto.config import DATA_DIR

    folder = DATA_DIR / "terminal"          # not the window's chat files, because an open window and the terminal would write over each other
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _write_json(path: Path, data: Any) -> None:
    from openpronto.safety import sealed

    sealed.write_json(path, data)


def _read_json(path: Path, default: Any) -> Any:
    from openpronto.safety import sealed

    try:
        data = sealed.read_json(path)
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def _remember_job(ids: list[str], request: str) -> None:
    """A checked job has several passes, each with its own id. Undo takes back all of them."""
    from openpronto.safety import vault

    jobs = _read_json(_store() / "jobs.json", [])
    _write_json(_store() / "jobs.json", [*jobs, {"ids": ids, "request": vault.masked(request)[:200], "at": time.time()}][-100:])


class Chat:
    """One conversation, in a file of its own so that two terminals don't overwrite each other."""

    def __init__(self, again: bool = False) -> None:
        files = sorted(_store().glob("chat-*.json")) if again else []
        old = _read_json(files[-1], {}) if files else {}
        self.path = files[-1] if old else self._new_path()
        rows = old.get("messages")
        self.messages: list[dict] = [m for m in (rows if isinstance(rows, list) else [])
                                     if isinstance(m, dict) and isinstance(m.get("content"), str) and m.get("role") in ("user", "assistant")]

    @staticmethod
    def _new_path() -> Path:
        return _store() / f"chat-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 1_000_000_000:09d}-{os.getpid()}.json"

    def start_over(self) -> None:
        self.path, self.messages = self._new_path(), []

    def add(self, asked: str, answer: str) -> None:
        self.messages += [{"role": "user", "content": asked}, {"role": "assistant", "content": answer}]
        self.save()

    def save(self) -> None:
        from openpronto.safety import vault

        rows = [{**m, "content": vault.masked(m["content"])} if m["role"] == "user" else m for m in self.messages[-300:]]
        _write_json(self.path, {"messages": rows})
        for old in sorted(self.path.parent.glob("chat-*.json"))[:-KEEP_CHATS]:
            old.unlink(missing_ok=True)


# ------------------------------------------------------------------ the app without its window
def window_is_open() -> bool:
    """Pronto's window is running. It keeps settings, routines and chats in memory and would write over a change made here."""
    if os.name == "nt":
        try:
            return INSTANCE_NAME in os.listdir("\\\\.\\pipe\\")
        except OSError:
            return True
    import tempfile

    return (Path(tempfile.gettempdir()) / INSTANCE_NAME).exists()


def _needs_closed_window(what: str) -> None:
    if window_is_open():
        raise Problem(f"Pronto's window is open and would write over this. {what} in the window, or quit Pronto from its tray icon first.")


def _start() -> None:
    """Before anything can open a connection or write a log line."""
    import logging
    from logging.handlers import RotatingFileHandler

    from openpronto.config import LOG_DIR

    root = logging.getLogger()
    if not any(h.get_name() == "terminal" for h in root.handlers):
        handler = RotatingFileHandler(LOG_DIR / "terminal.log", maxBytes=1_000_000, backupCount=1, encoding="utf-8", delay=True)     # not the window's log file
        handler.set_name("terminal")
        handler.setLevel(logging.WARNING)
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
        root.addHandler(handler)
    try:                                        # trust the Windows certificate store, as main.py does
        import truststore

        truststore.inject_into_ssl()
    except Exception:
        pass
    from openpronto.safety import net_policy

    net_policy.install()


def _tags(timeout: float = 5.0) -> list[dict]:
    """The models Ollama has. Starts Ollama when it is the usual one on this PC and isn't running, as the window does."""
    from openpronto.models import auto_runtime
    from openpronto.config import LLM

    url = f"{LLM.host.rstrip('/')}/api/tags"
    try:
        return list(auto_runtime._http_json(url, timeout=timeout).get("models") or [])
    except (OSError, ValueError):
        pass
    if LLM.host.rstrip("/") in ("http://127.0.0.1:11434", "http://localhost:11434") and auto_runtime.find_ollama_executable():
        note("Starting Ollama...")
        if auto_runtime.ensure_ollama_healthy()[0]:
            return list(auto_runtime._http_json(url, timeout=timeout).get("models") or [])
    raise Problem(f"Pronto can't reach Ollama, the program that runs the model, at {LLM.host}.\n"
                  "Open Ollama from the Start menu and try again. If it isn't installed, get it from ollama.com.", NO_MODEL)


def _is_chat_model(m: dict) -> bool:
    return bool(m.get("name")) and "embed" not in m["name"].lower()


def model_to_use(wanted: str = "") -> str:
    """The installed name of ``wanted``, or of the app's own model. Raises Problem when it isn't there."""
    from openpronto.safety import net_policy
    from openpronto.tools import pc_tools

    have = {m["name"]: m for m in _tags() if _is_chat_model(m)}
    if not have:
        raise Problem(f"No model is installed yet. This one fits your PC:\n  openpronto models pull {_recommended()}", NO_MODEL)
    asked = wanted or pc_tools.chat_model()
    name = pc_tools._match_installed(asked, set(have))
    if not name and not wanted:
        name = pc_tools._match_installed(pc_tools.choose_first_model(), set(have))
    if not name:
        raise Problem(f"The model {asked} isn't installed. You have: {', '.join(sorted(have))}.\nChoose one with: openpronto models use {sorted(have)[0]}", NO_MODEL)
    if net_policy.is_remote_model(have[name]):
        if net_policy.offline():
            raise Problem(f"{name} runs on ollama.com, and Pronto is offline. Choose a model that is on this PC.", NO_MODEL)
        note(f"{name} runs on ollama.com, so your text leaves this PC.")
    return name


def _recommended() -> str:
    from openpronto.models import hw_setup

    return hw_setup.recommend_model(hw_setup.detect_specs()).chat_model


class _Signal:
    """What a Qt signal is to the window's code: something with ``emit``."""

    def __init__(self, fn: Callable[..., None] = lambda *_a: None) -> None:
        self.emit = fn


class Result:
    """What came of one request."""

    def __init__(self) -> None:
        self.answer = ""
        self.outcome = ""                   # as in the Activity page: answered, changed files, not finished, stopped
        self.model = ""
        self.ids: list[str] = []            # the ids its file changes are recorded under
        self.refused: list[str] = []
        self.failed = self.stopped = self.quick = False
        self.report: dict | None = None     # the Coder's

    @property
    def code(self) -> int:
        if self.stopped:
            return STOPPED
        if self.quick:
            return OK
        if self.failed:
            return FAILED
        if self.report is not None and self.report.get("passed"):
            return OK                       # a refused command did not matter in the end
        if self.refused:
            return NOT_APPROVED
        if self.outcome in ("", "not finished") or self.report is not None and self.report.get("passed") is False:
            return FAILED
        return FAILED if re.search(r"^\*\*Not (?:done|finished|sure this is complete)\.\*\*", self.answer, re.M) else OK

    def note_id(self, turn_id: str) -> None:
        if turn_id and turn_id not in self.ids:
            self.ids.append(turn_id)

    def changes(self) -> list[dict]:
        from openpronto.safety.safety_gate import gate

        return [c for i in self.ids for c in gate.undo_mgr.changes_of(i)]


_TRAIL = re.compile(r"\A(?:\*.*?\u2026\*(?:\n|\Z))+\n?", re.S)      # the steps the window shows above an unfinished answer


class Shown:
    """Turns "the whole text so far" into what a terminal can do: add to the end."""

    def __init__(self, live: bool) -> None:
        self.live, self.printed, self.steps = live, "", []

    def so_far(self, text: str) -> None:
        trail = _TRAIL.match(text)
        if trail:
            self._steps([one_line(s) for s in re.findall(r"^\*(.*?)\u2026\*$", trail.group(0), re.S | re.M)])
            text = text[trail.end():]
        text = clean(text).lstrip()
        if not self.live or not text:
            return
        if not text.startswith(self.printed):       # the first draft was not good enough, and a new one begins
            self.pause()
            note("(looking at that again)")
        out(text[len(self.printed):], end="")
        self.printed = text

    def _steps(self, now: list[str]) -> None:
        """The window shows the last few steps. Print the ones that are new."""
        known = next((n for n in range(min(len(now), len(self.steps)), 0, -1) if self.steps[-n:] == now[:n]), 0)
        for step in now[known:]:
            self.pause()
            note(f"- {step}")
        self.steps = (self.steps + now[known:])[-20:]

    def started(self) -> bool:
        """Whether a step or some words have come."""
        return bool(self.printed or self.steps)

    def pause(self) -> None:
        """Something else is about to be written."""
        if self.printed and not self.printed.endswith("\n"):
            out()
        self.printed = ""

    def finish(self, answer: str) -> None:
        answer, done = clean(answer).strip(), self.printed.rstrip()
        if done and answer.startswith(done):
            out(answer[len(self.printed):] if answer.startswith(self.printed) else "")
        else:
            self.pause()
            out(answer)


class Session:
    """Runs requests through the window's code and shows what comes back. Use it in a ``with`` block."""

    def __init__(self, model: str = "", allow: Path | None = None, live: bool | None = None, routine: list[str] | None = None) -> None:
        self.model, self.allow = model, allow
        self.routine = routine              # the folders a routine is about; None when somebody typed the request
        self.live = is_console(sys.stdout) if live is None else live      # show words as they come
        self.questions: queue.Queue = queue.Queue()
        self.mine = threading.local()       # of the working thread: the result it fills, and the tool it is running
        self.result, self.host = Result(), None
        self._busy = 0
        self._undo: list[Callable[[], None]] = []

    # ------------------------------------------------------ setting up
    def __enter__(self) -> Session:
        try:
            self._connect()
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_exc: Any) -> None:
        while self._undo:
            self._undo.pop()()

    def _patch(self, where: Any, name: str, new: Any) -> None:
        old = getattr(where, name)
        setattr(where, name, new)
        self._undo.append(lambda: setattr(where, name, old))

    def _connect(self) -> None:
        """Hook into the app's modules, in this process only, as benchmarks/run.py does."""
        from openpronto.chat import activity
        from openpronto.models import cloud_brain
        from openpronto.coder import coder
        from openpronto.safety import file_guard
        from openpronto.tools import pc_tools
        from openpronto.system import resource_monitor
        from openpronto.coder import sandbox
        from openpronto.ui import workspace_ui
        from openpronto.safety.safety_gate import gate

        self.ui, self.pc = workspace_ui, pc_tools
        log, monitor = activity.activity(), resource_monitor.monitor
        real_tool, real_pick, real_cloud, real_box = pc_tools.run, pc_tools.pick_model, cloud_brain.active, sandbox.run
        real_save, real_coder, workspace = log.save, coder.run, pc_tools.DEFAULT_WORK_DIR

        def tool(name: str, args: dict, **kw: Any) -> str:
            self.mine.step, self._busy = (name, args), self._busy + 1       # so that the approval knows which step it is about
            try:
                out = real_tool(name, args, **kw)
                if name == "run_powershell" and not someone_is_there() and str(out).startswith("Action withheld"):
                    out = f"{out} {NO_COMMANDS}"
                return out
            finally:
                self.mine.step, self._busy = None, self._busy - 1
                self._mine().note_id(kw.get("turn_id") or "")

        def pick(text: str, default: str, *a: Any, **kw: Any) -> tuple[str, str, bool]:
            return (self.model, "", False) if self.model else real_pick(text, default, *a, **kw)        # --model means that model, whatever is asked

        def save(turn: Any, outcome: str) -> None:
            result = self._mine()
            result.outcome, result.model = outcome, turn.model
            result.note_id(turn.id)
            real_save(turn, outcome)

        def code(*a: Any, **kw: Any) -> tuple[str, dict]:
            answer, self._mine().report = real_coder(*a, **kw)
            return answer, self._mine().report

        def box(*a: Any, root: Any = None, **kw: Any) -> dict:
            return real_box(*a, root=workspace / "Sandbox", **kw)       # and not a Sandbox folder wherever the terminal is

        real_tools = pc_tools.tools_for

        def tools_for(text: str, *a: Any, **kw: Any) -> list[dict]:
            """With nobody there, every command is refused. Offering them cost a file job several rounds of asking for one after another."""
            got = real_tools(text, *a, **kw)
            if someone_is_there() or not pc_tools.is_file_job(text) or _NAMES_A_COMMAND.search(text):
                return got
            return [t for t in got if t["function"]["name"] != "run_powershell"]

        self._patch(pc_tools, "run", tool)
        self._patch(pc_tools, "tools_for", tools_for)
        self._patch(pc_tools, "pick_model", pick)
        self._patch(cloud_brain, "active", lambda: not self.model and real_cloud())
        self._patch(coder, "run", code)
        self._patch(sandbox, "run", box)
        self._patch(log, "save", save)
        self._patch(monitor, "_override", bool(self.model))
        self._patch(file_guard, "own_workspace", workspace)     # the terminal's folder is where names belong, not a folder that may be changed freely
        place = self.work_folder()
        if place:                                       # "make notes.txt" means here, as with any other command
            self._patch(pc_tools, "DEFAULT_WORK_DIR", place)
        gate.set_install_approver(lambda action: self.approve("Pronto", action) != "deny")
        self._undo.append(lambda: gate.set_install_approver(None))
        monitor.sample_once()           # a laptop on battery or a full graphics card gets a smaller model, as in the window
        if cloud_brain.active():
            note(f"Answers come from {cloud_brain.label()}, because you switched it on. Your text leaves this PC.")

    def use_model(self, name: str) -> None:
        from openpronto.system import resource_monitor

        self.model = name
        resource_monitor.monitor._override = bool(name)

    def work_folder(self) -> Path | None:
        """Where names without a folder belong: the allowed folder, else the terminal's. Not a drive, the user folder or a Windows folder."""
        from openpronto.coder import coder

        if self.allow:
            return self.allow
        if self.routine is not None:
            return None                 # it works where it does in the window
        here = Path(os.path.realpath(Path.cwd()))
        if any(here.is_relative_to(own) for own in _own_folders()):
            return None
        return here if here in {Path.home() / n for n in HOME_FOLDERS} or not coder.not_a_project(here) else None

    def about_here(self, typed: str) -> str:
        """What the model needs to know about the terminal's folder. Without it, "my Receipts folder" was looked for in the user folder."""
        place = self.work_folder()
        if not place:
            return ""
        words = {w.strip(".,;:!?\"'()").rstrip("\\/").lower() for w in typed.split()}
        try:
            with os.scandir(place) as entries:
                named = sorted((e.name, e.is_dir()) for e in entries if e.name.lower() in words)[:10]
        except OSError:
            named = []
        found = "".join(f"\n- {'folder' if folder else 'file'}: {place / name}" for name, folder in named)
        return f"\n\nThe user's terminal is in the folder {place}. Names without a folder belong there." + (f" The request names these, use the full paths:{found}" if found else "")

    def _mine(self) -> Result:
        return getattr(self.mine, "result", self.result)

    # ------------------------------------------------------ the stand-in window
    def _new_host(self, result: Result) -> Any:
        window, session = self.ui.WorkspaceWindow, self

        class Host:
            jarvis = None
            _stream_once, _history, _run_coder, _offer_skill = window._stream_once, window._history, window._run_coder, window._offer_skill

            def __init__(self) -> None:
                self.cancel: set[str] = set()
                self.state: dict = {"routine": session.routine is not None, "files": session.routine or [str(p) for p in [session.work_folder()] if p]}
                self.closed = False
                self.show = Shown(session.live)
                self.stream_started = self.busy_changed = _Signal()
                self.moved = time.monotonic()               # when the last word or step came
                self.stream_chunk = _Signal(lambda _key, text: None if self.closed or self.cancel else (setattr(self, "moved", time.monotonic()), self.show.so_far(text)))
                self.stream_finished = _Signal(lambda _key, _id, _who, text: setattr(result, "answer", text))

            def _stream(self, *a: Any, **kw: Any) -> str:
                return window._stream(self, *a, routine_state=self.state, **kw)

            def _bot(self, bot_id: str) -> dict | None:
                return next((b for b in _bots() if b.get("id") == bot_id), None)

            def _chat_background(self, _text: str) -> str:
                return ""

            def _approved(self, who: str, action: str, _key: str) -> str:
                return "deny" if self.cancel else session.approve(who, action, self)

        return Host()

    def approve(self, who: str, action: str, host: Any = None) -> str:
        """The answer for one step. Called from the working thread; the question is asked in the main one."""
        from openpronto.safety import file_guard

        result, step = self._mine(), getattr(self.mine, "step", None)
        note_, kind = getattr(action, "note", ""), getattr(action, "kind", "other")
        if step and host is not None and kind in ("change", "delete") and "gone for good" not in note_ and covered(*step, self.allow):
            note(f"Allowed by --allow-changes-in: {one_line(action)[:200]}")
            return "once"
        if step and step[0] == "run_powershell" and not step[1].get("cwd"):
            action = file_guard.Ask(f"{action}\nIt runs in this folder: {self.pc.DEFAULT_WORK_DIR}", kind)        # here that is the terminal's folder, not Pronto's workspace
        said = "deny"
        if not someone_is_there():
            more = " --allow-changes-in FOLDER allows file changes in one folder." if step and step[0] in _FILE_STEPS else ""
            shown = clean(action, "\ufffd").replace("\n", "\n  | ")
            note(f"Not allowed, because nobody can answer here:\n  | {shown[:1500]}\nRun it in a terminal window to be asked.{more}", "33")
        elif threading.current_thread() is threading.main_thread():
            said = ask_approval(who, action)
        else:
            asked = {"who": who, "text": action, "said": "deny", "done": threading.Event()}
            self.questions.put(asked)
            while not asked["done"].wait(0.1):
                if host is not None and host.cancel:
                    return "deny"
            said = asked["said"]
        if said == "deny":
            result.refused.append(clean(action, "\ufffd"))
        return said

    # ------------------------------------------------------ one request
    def ask(self, text: str, typed: str, before: list[dict], images: list[str] | None = None, project: str = "") -> Result:
        """Answer ``text``. ``typed`` is the part the user wrote; files and piped text can inform but not approve anything."""
        from openpronto.safety.safety_gate import gate

        result = self.result = Result()
        host = self.host = self._new_host(result)
        host.show.live = self.live and not project and not self.is_job(typed)
        self.ui._typed[text] = typed
        message = {"role": "user", "content": text, "ts": time.time()}
        if project:
            bot = {**(host._bot("coder") or {}), "id": "coder", "name": "Coder", "project": project, "messages": [message], "last_job": ""}
            if self.model:
                bot |= {"model": self.model, "model_picked": True}
        else:
            bot = {"id": "terminal", "name": "Pronto", "model": self.model or self.pc.chat_model(), "pc_access": True, "messages": [*before, message]}

        def run() -> None:
            self.mine.result = result
            from openpronto.memory import cut_off

            key, job = CODER_KEY if project else CHAT_KEY, ""
            if self.routine is None and not images and (project or self.is_job(typed)):
                job = cut_off.jobs().begin("terminal", key, typed, text, project or str(self.work_folder() or ""), self.model)
            try:
                if project:
                    host._run_coder(CODER_KEY, bot, text)
                else:
                    host._stream(CHAT_KEY, bot, "You are Pronto, a helpful assistant." + self.about_here(typed), host._history(bot, group=False), images or [])
            except Exception as e:
                import logging

                logging.getLogger("jarvis.terminal").exception("request failed")
                result.failed, result.answer = True, f"{type(e).__name__}: {e}"
            finally:
                cut_off.jobs().end(job)

        self._wait(threading.Thread(target=run, daemon=True), host)
        host.closed = True
        result.failed = result.failed or bool(host.state.get("failed")) or bool(project) and result.report is None
        result.stopped = bool(host.cancel)
        result.answer = _tidy(result.answer)
        result.ids = [i for i in result.ids if gate.undo_mgr.changes_of(i)]
        if result.ids:
            _remember_job(result.ids, typed)
        return result

    def is_job(self, typed: str) -> bool:
        """The window's own test for work, as opposed to talk. Drafts of a job are not shown: its answer is checked first."""
        from openpronto.tools import mcp_client

        return bool(self.pc.is_file_job(typed) or mcp_client.manager.about(typed) or self.pc.needs_agent(typed))

    def _wait(self, worker: threading.Thread, host: Any) -> None:
        """Ask what the worker wants to know. Ctrl+C stops the answer, and a second one leaves."""
        from openpronto.ui import waiting

        since, told = 0.0, 0.0
        worker.start()
        host.moved = time.monotonic()
        while worker.is_alive():
            asked = None
            waited = time.monotonic() - host.moved
            if waited < waiting.QUIET:
                told = 0.0
            elif not told or told < waiting.LONG <= waited:        # once, and once more when it has been long
                model = self.model or self.pc.chat_model()
                note(waiting.words(waited, model, waiting.look(model), host.show.started()))
                told = waited
            try:
                if since and not self._busy and time.monotonic() - since > 1.5:
                    return              # it waits for the model's next word, and does nothing more when that comes
                asked = self.questions.get(timeout=0.05)
                if not host.cancel:
                    host.show.pause()
                    asked["said"] = ask_approval(asked["who"], asked["text"])
            except queue.Empty:
                continue
            except KeyboardInterrupt:
                if since:
                    raise
                since = time.monotonic()
                host.cancel.update((CHAT_KEY, CODER_KEY))
                host.show.pause()
                note("Stopping after the step that is running. Press Ctrl+C again to leave now." if self._busy else "Stopping.")
            finally:
                if asked:
                    asked["done"].set()


def _bots() -> list[dict]:
    """The window's agents, only to look at."""
    from openpronto.config import DATA_DIR

    return [b for b in _read_json(DATA_DIR / "workspace_bots.json", []) if isinstance(b, dict)]


def _tidy(answer: str) -> str:
    """Without the lines that point to buttons and pages of the window."""
    answer = re.sub(r"\n*^\*Activity entries: \d+\.\*$", "", answer, flags=re.M)
    answer = re.sub(r"\n*Say \*\*undo\*\* to take all of it back\. The changes are listed line by line under Activity\.", "", answer)
    return re.sub(r" Say \*\*undo\*\* to take it back\.", "", answer).strip()


# ------------------------------------------------------------------ what to send
_HERE = re.compile(r"\b(?:here|this (?:folder|directory)|current (?:folder|directory))\b", re.I)
_FILE_NAME = re.compile(r"(?<![\w\\/.:@])[\w-]+\.[A-Za-z][A-Za-z0-9]{0,4}\b(?![\\/(])")       # "add butter to shopping.txt" means the one here


def compose(typed: str, files: list[str], piped: str, session: Session) -> tuple[str, list[str]]:
    """The message for the model, with files and piped text set apart from what the user typed, and the pictures."""
    from openpronto.safety.safety_gate import Provenance, gate, with_reminder

    pc, parts, images = session.pc, [typed], []
    if session.work_folder() and not pc._existing_paths(typed) and not pc.known_dirs(typed) and (
            session.allow or _HERE.search(typed) or _FILE_NAME.search(typed) or pc.is_file_job(typed)):
        parts[0] += f"\n\n(The folder I am in is {pc.DEFAULT_WORK_DIR}. A file name without a folder means a file in it.)"

    def attach(name: str, text: str) -> None:
        found = gate.camel.scan_untrusted(text, Provenance.UNTRUSTED_FILE, name)
        parts.append(with_reminder(f"{clean(name)}:\n```\n{shorten(text, name)}\n```", found))

    for given in files:
        path = Path(given).expanduser().absolute()
        if not path.is_file():
            raise Problem(f"File not found: {path}", USAGE)
        kind = path.suffix.lower()
        if kind in session.ui.IMAGE_SUFFIXES:
            picture = session.ui.image_file_b64(path)
            if not picture:
                raise Problem(f"That picture can't be opened: {path}", USAGE)
            images.append(picture)
        elif kind in (".pdf", ".docx"):
            attach(path.name, pc.read_file(str(path)))
        else:
            with path.open("rb") as stream:
                raw = stream.read(MOST_READ)
            if b"\x00" in raw[:4096] and raw[:2] not in (b"\xff\xfe", b"\xfe\xff"):
                raise Problem(f"That is not a text file: {path}", USAGE)
            attach(path.name, _decode(raw))
    if piped.strip():
        attach("Text from the pipe", piped)
    return "\n\n".join(parts), images


def _no_passwords(text: str) -> None:
    from openpronto.safety import vault

    if vault.wants_to_keep(text) or vault.holds_password(text):
        raise Problem("Don't put a password in a command: other programs and the command history can see it. "
                      "Save logins in Pronto's window, under Settings. Nothing was sent to the model.", USAGE)


def _quick(typed: str) -> str | None:
    """"What time is it" and "open notepad" need no model, as in the window."""
    from openpronto.chat import instant

    if re.match(r"\W*(?:open|launch|start|run|bring up|pull up)\b", typed, re.I):
        instant.warm()
    return instant.try_run(typed)


# ------------------------------------------------------------------ commands
def _as_json(result: Result, **more: Any) -> dict:
    status = {OK: "done", FAILED: "failed" if result.failed else "not finished", NOT_APPROVED: "not approved", STOPPED: "stopped"}[result.code]
    return {"answer": clean(result.answer), "status": status, "exit_code": result.code, "model": result.model,
            "changes": [{"action": c["action"], "path": c["path"], "to": c["dest_path"]} for c in result.changes()],
            "not_approved": result.refused, "undo_id": result.ids[0] if result.ids else "", **more}


def print_json(data: Any) -> None:
    out(json.dumps(data, ensure_ascii=False, indent=2))


def _undo_hint(result: Result) -> None:
    if result.ids:
        note(f"Take the file changes back with: openpronto undo {result.ids[0]}")


def cmd_ask(args: argparse.Namespace) -> int:
    typed = " ".join(args.question).strip()
    if not typed:
        raise Problem('Say what you want, for example: openpronto ask "what went wrong?"', USAGE)
    _no_passwords(typed)
    allow, piped = folder_to_allow(args.allow_changes_in), "" if args.no_input else piped_text()
    if not piped.strip() and not args.file:
        quick = _quick(typed)
        if quick:
            result = Result()
            result.answer, result.quick = quick, True
            if args.json:
                print_json(_as_json(result))
            else:
                out(clean(quick))
            return OK
    from openpronto.models import cloud_brain

    if args.model:
        args.model = model_to_use(args.model)
    elif not cloud_brain.active():
        model_to_use()                  # says so now when it isn't there
    with Session(args.model, allow, live=False if args.json else None) as session:
        text, images = compose(typed, args.file, piped, session)
        result = session.ask(text, typed, [], images)
        if args.json:
            print_json(_as_json(result))
        elif not result.stopped:
            session.host.show.finish(result.answer)
        _undo_hint(result)
        return result.code


def _print_diffs(changes: list[dict], most: int = 400) -> None:
    left = most
    for c in changes:
        lines = clean(c.get("diff") or _change_line(c)).split("\n")
        for line in lines[:left]:
            out(paint(line, "32" if line.startswith("+") else "31" if line.startswith("-") else "36" if line.startswith("@@") else "0", sys.stdout))
        left -= len(lines)
        if left <= 0:
            note(f"There are more than {most} lines. See all of them under Activity in the window.")
            return
    if changes:
        out()


def cmd_code(args: argparse.Namespace) -> int:
    from openpronto.coder import coder
    from openpronto.system import features

    if not features.is_enabled("coding"):
        raise Problem("The Coder is not added. Add it with: openpronto addons add coding", FAILED)
    typed = " ".join(args.task).strip()
    if not typed:
        raise Problem('Say what to do, for example: openpronto code . "fix the failing test"', USAGE)
    _no_passwords(typed)
    folder = Path(args.folder).expanduser().absolute()
    why = coder.not_a_project(folder)
    if why:
        raise Problem(f"{folder}: {why}", USAGE)
    folder, piped = folder.resolve(), "" if args.no_input else piped_text()
    _tags()                             # says so when Ollama isn't there
    bot = next((b for b in _bots() if b.get("id") == "coder" and b.get("model_picked")), {})
    model = model_to_use(args.model or coder.pick_model(bot.get("model") or "")[0])
    note(f"The Coder works in {folder} with {model}. It changes files there without asking. Commands outside its sandbox are asked first.")
    request = f"{typed}\n\nText from the pipe:\n```\n{shorten(piped, 'The piped text')}\n```" if piped.strip() else typed
    with Session(model, live=False) as session:
        result = session.ask(request, typed, [], project=str(folder))
        changes, report = result.changes(), result.report or {}
        if args.json:
            files = [{"name": n, "added": a, "removed": r, "kind": k} for n, a, r, k in report.get("files", [])]
            print_json(_as_json(result, checked=report.get("proof", ""), passed=report.get("passed"), files=files, diff=clean("\n".join(c["diff"] for c in changes))))
        else:
            _print_diffs(changes)
            out(clean(result.answer))
        _undo_hint(result)
        return result.code


CHAT_HELP = """/new      start a new conversation
/model    show the model. /model NAME uses another one in this conversation
/undo     take back the file changes of the last job
/help     this list
/exit     leave
Ctrl+C stops the answer. Press it again to leave."""


def cmd_chat(args: argparse.Namespace) -> int:
    from openpronto.models import cloud_brain

    allow = folder_to_allow(args.allow_changes_in)
    if args.model:
        args.model = model_to_use(args.model)
    elif not cloud_brain.active():
        model_to_use()
    with Session(args.model, allow) as session:
        return _Talk(session, Chat(args.go_on)).run()


class _Talk:
    """The conversation: reads a line, runs a command or answers it, until the user leaves."""

    def __init__(self, session: Session, chat: Chat) -> None:
        self.session, self.chat = session, chat
        self.after_job, self.code = False, OK

    def model(self) -> str:
        from openpronto.models import cloud_brain

        return self.session.model or (cloud_brain.label() if cloud_brain.active() else self.session.pc.chat_model())

    def run(self) -> int:
        note(f"Pronto, with {self.model()}. /help shows the commands.")
        if self.chat.messages:
            note(f"Going on with your last conversation ({len(self.chat.messages)} messages).")
        console, leaving = is_console(sys.stdin), False
        while True:
            try:
                if console:
                    print(paint("\nyou> ", "1", sys.stderr), end="", file=sys.stderr, flush=True)
                line = sys.stdin.readline()
                if not line and console:
                    time.sleep(0.1)         # see read_answer
            except KeyboardInterrupt:
                if leaving:
                    return STOPPED
                leaving = True
                note("\nPress Ctrl+C again to leave.")
                continue
            if not line or line.strip() in ("/exit", "/quit"):
                return self.code
            leaving = False
            if not line.strip():
                continue
            try:
                self.handle(line.strip())
            except Problem as e:
                note(str(e), "33")
                self.code = e.code
            except KeyboardInterrupt:
                return STOPPED

    def handle(self, typed: str) -> None:
        from openpronto.tools import skills
        from openpronto.safety import vault

        word, _, rest = typed.partition(" ")
        if word == "/help":
            note(CHAT_HELP, "0")
        elif word == "/new":
            self.chat.start_over()
            self.session.ui._made.pop(CHAT_KEY, None)
            self.after_job = False
            note("New conversation.")
        elif word == "/model":
            if rest.strip():
                self.session.use_model(model_to_use(rest.strip()))
            note(f"Using {self.model()} in this conversation.")
        elif word == "/undo":
            undo("")
        elif re.fullmatch(r"/[\w-]+", word) and not skills.named(typed):
            note(f"There is no command {word}. /help shows them all.")
        elif vault.wants_to_keep(typed):
            note("Save logins in Pronto's window, under Settings. What you typed was not kept and not sent to the model.")
        elif vault.asks_for_password(typed):
            note("Pronto doesn't show passwords in a terminal. Ask in the window, and it copies the password for you.")
        else:
            self.answer(typed)

    def answer(self, typed: str) -> None:
        quick = _quick(typed)
        if quick:
            out(clean(quick))
            self.chat.add(typed, quick)
            self.code = OK
            return
        text, _images = compose(typed, [], "", self.session)
        result = self.session.ask(text, typed, self.chat.messages)
        if not result.stopped:
            self.session.host.show.finish(result.answer)
        if not result.failed:               # an error is not part of the conversation: the next answer would be about it
            self.chat.add(typed, result.answer or "Stopped.")
        if result.ids:
            note("/undo takes the file changes back.")
        self.after_job = self.session.pc.is_file_job(typed, after_file_job=self.after_job)
        self.code = result.code


# ------------------------------------------------------------------ undo
def _jobs_to_undo() -> list[dict]:
    """The recorded file changes that are still there, grouped by request, newest first."""
    from openpronto.safety.safety_gate import gate

    jobs = {i: j for j in _read_json(_store() / "jobs.json", []) if isinstance(j, dict) and isinstance(j.get("ids"), list) for i in j["ids"]}
    groups: dict[str, dict] = {}
    for row in gate.undo_mgr.list_undo(limit=200):
        job = jobs.get(row["turn_id"])
        key = str(job["ids"][0]) if job else row["turn_id"] or row["op_id"]
        group = groups.setdefault(key, {"id": key, "at": row["created_at"], "request": str((job or {}).get("request", "")), "rows": []})
        group["rows"].append(row)
    return list(groups.values())


def _change_line(row: dict) -> str:
    verb = {"write_file": "wrote", "edit_file": "edited", "set_value": "changed", "append_text": "added to", "move_path": "moved", "copy_path": "copied to",
            "delete_path": "deleted", "make_folder": "made"}.get(row["action"], row["action"])
    return f"{verb} {one_line(row['path'])}" + (f" to {one_line(row['dest_path'])}" if row["dest_path"] else "")


def undo(which: str) -> int:
    from openpronto.safety.safety_gate import gate

    jobs = _jobs_to_undo()
    job = next((j for j in jobs if j["id"] == which), None) if which else jobs[0] if jobs else None
    if job is None:
        if which:
            raise Problem(f"There is nothing to undo under {one_line(which)}. See the list with: openpronto undo --list")
        note("There are no recorded file changes to undo.")
        return OK
    rows = job["rows"]
    about = f" ({one_line(job['request'])[:100]})" if job["request"] else ""
    if not confirm(f"Take back {len(rows)} file change{'s' if len(rows) != 1 else ''} from {time.strftime('%Y-%m-%d %H:%M', time.localtime(job['at']))}{about}?\n"
                   + "\n".join(f"  {_change_line(r)}" for r in rows)):
        note("Nothing was undone.")
        return NOT_APPROVED
    said = [gate.undo_mgr.undo(row["op_id"]) for row in rows]           # newest first
    out(clean("\n".join(said)))
    return OK if all(s.startswith("Undid") for s in said) else FAILED


def cmd_resume(args: argparse.Namespace) -> int:
    """Carry on with a job that was cut off: the terminal was closed, or the PC lost power."""
    from openpronto.memory import cut_off

    rows = cut_off.jobs().left("terminal")
    if args.id:
        rows = [r for r in rows if r["id"] == args.id]
    if args.list or not rows:
        for r in rows:
            out(f"{r['id']}  {one_line(r['typed'])[:90]}\n    {cut_off.in_words(r)}")
        if not rows:
            out(f"There is no job {clean(args.id)} to carry on with." if args.id else "No job was cut off.")
        return FAILED if args.id and not rows else OK
    row = rows[0]
    if args.forget:
        cut_off.jobs().end(row["id"])
        out(f"Forgotten: {one_line(row['typed'])[:90]}")
        return OK
    folder = Path(row["folder"]) if row["folder"] else None
    if folder and not folder.is_dir():
        raise Problem(f"The folder of that job is gone: {folder}. Forget the job with: openpronto resume {row['id']} --forget", FAILED)
    coding = row["chat"] == CODER_KEY
    allow = folder_to_allow(args.allow_changes_in)
    model = model_to_use(row["model"]) if row["model"] else ""
    note(f"Carrying on with: {one_line(row['typed'])[:200]}")
    if folder and not coding:
        os.chdir(folder)
    with Session(model, allow, live=False) as session:
        cut_off.jobs().end(row["id"])
        result = session.ask(cut_off.request_again(row), row["typed"], [], project=str(folder) if coding else "")
        out(clean(result.answer))
        _undo_hint(result)
        return result.code


def cmd_undo(args: argparse.Namespace) -> int:
    if not args.list:
        return undo(args.id)
    for job in _jobs_to_undo()[:20]:
        out(f"{job['id']}  {time.strftime('%Y-%m-%d %H:%M', time.localtime(job['at']))}  {one_line(job['request'])[:80]}")
        for row in job["rows"][:10]:
            out(f"    {_change_line(row)}")
        if len(job["rows"]) > 10:
            out(f"    and {len(job['rows']) - 10} more")
    return OK


# ------------------------------------------------------------------ models
def _registry_size(name: str) -> int:
    """The download size in bytes, from Ollama's own list. 0 when it can't be read."""
    import urllib.request

    model, _, tag = name.partition(":")
    if model.count("/") > 1 or "/" in model and "." in model.split("/")[0]:
        return 0                                # from another site
    url = f"{REGISTRY}/v2/{model if '/' in model else f'library/{model}'}/manifests/{tag or 'latest'}"
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.docker.distribution.manifest.v2+json"})
    try:
        with urllib.request.urlopen(request, timeout=8) as resp:
            data = json.loads(resp.read(1_000_000))
        return sum(int(part.get("size") or 0) for part in [data.get("config") or {}, *(data.get("layers") or [])])
    except (OSError, ValueError, AttributeError, TypeError):
        return 0


def _tune(args: argparse.Namespace) -> int:
    from openpronto.models import compute, setups, tune
    from openpronto.tools import pc_tools

    name = model_to_use(args.name.strip() if args.name else pc_tools.chat_model())
    note("This takes one to five minutes and loads the model several times. Your Ollama keeps running.")
    found = (tune.compare_cpu if compute.cpu_only() else tune.compare)(name, pc_tools.effective_ctx(), say=note)
    if found is None:
        raise Problem("It could not be measured. Check that Ollama is running and nothing else is using the model.", FAILED)
    if args.json:
        print_json(found)
    else:
        before = found.get("before")
        out(f"{clean(name)}: {found['why']}")
        out(f"Reading {before['read']} -> {found['read']} tokens a second, writing {before['write']} -> {found['write']}.")
        if found["env"] and not setups.cache_on():
            out("The expert cache is an engine setting. Pronto uses it whenever it starts Ollama itself. To use it with an Ollama that is already running,")
            out("add LLAMA_ARG_MOE_CACHE_FIT=1 to your Windows environment variables, then quit Ollama from the tray and start it again.")
    return OK


def cmd_addons(args: argparse.Namespace) -> int:
    from openpronto.system import addons

    if args.action == "list":
        rows = addons.listing()
        if args.json:
            print_json(rows)
        else:
            for r in rows:
                out(f"{r['name']:<9}{'part of the app' if r['built_in'] else 'installed' if r['installed'] else 'not installed':<17}{r['about']}")
        return OK
    try:
        if args.action == "remove":
            gone = addons.remove(args.name)
            note(f"Removed: {', '.join(gone) or 'nothing to uninstall'}.")
        else:
            note("Installing. This can take a while...")
            addons.add(args.name, upgrade=args.action == "update")
            note("Done. Restart Pronto if it is open.")
    except addons.AddonError as e:
        raise Problem(str(e)) from None
    return OK


def cmd_update(args: argparse.Namespace) -> int:
    from openpronto.core import settings
    from openpronto.system import updates

    if args.when_there_is_one:
        settings.set("updates", args.when_there_is_one)
        note(f"Updates are now: {args.when_there_is_one}.")
        return OK
    try:
        release = updates.newest()
        if release is None:
            out(f"OpenPronto {version()} is the newest version.")
            return OK
        out(f"OpenPronto {release['version']} is out. You have {version()}.")
        if not updates.installed_by_setup():
            out("Update it the way you installed it, for example: pip install -U openpronto")
        elif confirm("Download and install it now? Pronto closes while it installs."):
            updates.install(updates.download(release), release)
    except updates.UpdateError as e:
        raise Problem(str(e)) from None
    return OK


def cmd_models(args: argparse.Namespace) -> int:
    from openpronto.safety import net_policy
    from openpronto.tools import pc_tools

    if args.action == "list":
        now = pc_tools.chat_model()
        rows = [{"name": m["name"], "gb": round((m.get("size") or 0) / 1e9, 1), "in_use": pc_tools._match_installed(now, {m["name"]}) is not None,
                 "on_this_pc": not net_policy.is_remote_model(m)} for m in sorted(_tags(), key=lambda m: m.get("name", "")) if _is_chat_model(m)]
        if args.json:
            print_json(rows)
        elif not rows:
            note(f"No model is installed yet. This one fits your PC:\n  openpronto models pull {_recommended()}")
        else:
            for r in rows:
                where = f"{r['gb']} GB" if r["on_this_pc"] else "runs on ollama.com"
                out(f"{'*' if r['in_use'] else ' '} {clean(r['name'])}  {where}")
        return OK
    if args.action == "tune":
        return _tune(args)
    if args.action == "compute":
        from openpronto.core import settings
        from openpronto.models import compute

        if args.where:
            _needs_closed_window("Choose this under Settings, Performance")
            settings.set("compute", args.where)
        out("Pronto uses the processor only." if compute.cpu_only() else "Pronto uses the graphics card when it helps.")
        out(f"{clean(pc_tools.chat_model())} runs on: {compute.where(pc_tools.chat_model())}")
        return OK
    name = args.name.strip()
    if not re.fullmatch(r"[A-Za-z0-9][\w.\-/]*(?::[\w.\-]+)?", name) or ".." in name:
        raise Problem(f"That is not a model name: {one_line(name)}", USAGE)
    if args.action == "pull":
        return _pull(name)
    name = model_to_use(name)
    _needs_closed_window("Choose the model")
    pc_tools.set_chat_model(name)
    _use_in_window(name)
    out(f"Pronto now uses {name}.")
    return OK


def _use_in_window(name: str) -> None:
    """The window's agents keep their model by name. Those nobody chose one for follow, as when it is changed there."""
    from openpronto.config import DATA_DIR

    bots = _bots()
    for b in bots:
        if not b.get("model_picked") or b.get("id") == "jarvis-main":
            b["model"] = name
    if bots:
        _write_json(DATA_DIR / "workspace_bots.json", bots)


def _pull(name: str) -> int:
    from openpronto.models import auto_runtime
    from openpronto.models import hw_setup
    from openpronto.safety import net_policy
    from openpronto.tools import pc_tools

    if net_policy.is_remote_model(name):
        raise Problem(f"{name} runs on ollama.com and not on this PC, so there is nothing to download.", USAGE)
    if pc_tools._match_installed(name, {m.get("name", "") for m in _tags()}):
        out(f"{name} is already installed. Use it with: openpronto models use {name}")
        return OK
    blocked = net_policy.refuse("downloading a model", name)
    if blocked:
        raise Problem(blocked)
    size = _registry_size(name)
    gb = size / 1e9 if size else hw_setup.estimated_model_vram_gb(name)
    folder = auto_runtime.managed_models_dir()
    free = auto_runtime.detect_free_disk_gb(folder if folder.exists() else Path(folder.anchor))
    if 0 < free < gb + 1:
        raise Problem(f"Not enough disk space: {name} needs about {gb + 1:.0f} GB and {free:.0f} GB is free.")
    about = f"{gb:.1f} GB" if size else f"about {gb:.0f} GB. That is a guess, because the exact size can't be read"
    source = name.split("/")[0] if "/" in name and "." in name.split("/")[0] else "ollama.com"
    if not confirm(f"Download {name} from {source}? Size: {about}.\n{free:.0f} GB is free on the drive of {folder}."):
        note("Nothing was downloaded.")
        return NOT_APPROVED
    shown = [""]

    def progress(percent: int, status: str) -> None:
        line = f"{one_line(status)[:50]} {percent}%" if percent >= 0 else one_line(status)[:50]
        if line != shown[0]:
            shown[0] = line
            if is_console(sys.stderr):
                print(f"\r{line:<56}", end="", file=sys.stderr, flush=True)

    try:
        hw_setup.pull_model(name, on_progress=progress)
    except (RuntimeError, OSError) as e:
        raise Problem(f"\nThe download failed: {one_line(e)}") from e
    note("")
    out(f"{name} is installed. Use it with: openpronto models use {name}")
    return OK


# ------------------------------------------------------------------ status, routines, skills, settings
def version() -> str:
    """The newest version named in CHANGELOG.md, or that of the installed package."""
    try:
        with (HERE / "CHANGELOG.md").open(encoding="utf-8") as f:
            for line in f:
                found = re.match(r"## v?(\d+\.\d+[\w.]*)", line)
                if found:
                    return found.group(1)
    except OSError:
        pass
    from importlib import metadata

    try:
        return metadata.version("openpronto")
    except metadata.PackageNotFoundError:
        return "unknown"


START_WINDOW = ["-m", "openpronto", "--workspace"]


def cmd_window(_args: argparse.Namespace) -> int:
    """Open the window and give the terminal back."""
    import subprocess

    python = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(python if python.is_file() else sys.executable), *START_WINDOW], cwd=str(HERE), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x8 | 0x200 if sys.platform == "win32" else 0)
    out("Pronto's window is opening.")
    return OK


def cmd_status(args: argparse.Namespace) -> int:
    import platform

    from openpronto.models import auto_runtime
    from openpronto.models import cloud_brain
    from openpronto.models import compute
    from openpronto.models import hw_setup
    from openpronto.safety import net_policy
    from openpronto.tools import pc_tools
    from openpronto.config import DATA_DIR, LLM
    from openpronto.safety.modes import mode_manager

    net, specs, model = net_policy.current(), hw_setup.detect_specs(), pc_tools.chat_model()
    try:
        ollama = str(auto_runtime._http_json(f"{LLM.host.rstrip('/')}/api/version", timeout=3).get("version") or "running")
    except (OSError, ValueError):
        ollama = ""
    installed = bool(ollama and pc_tools._match_installed(model, pc_tools.installed_models()))
    cloud, opened = cloud_brain.label() if cloud_brain.active() else "", window_is_open()
    code = OK if installed or cloud else NO_MODEL
    if args.json:
        print_json({"version": version(), "ollama": ollama, "ollama_address": LLM.host, "model": model, "model_installed": installed, "cloud_model": cloud,
                    "graphics_card": specs.gpu_name, "graphics_memory_gb": specs.vram_gb, "memory_gb": specs.ram_gb, "processor": specs.cpu_name,
                    "context": pc_tools.effective_ctx(), "offline": net.offline, "offline_reason": net.reason, "requests_from_this_pc_only": net.pc_only,
                    "mode": mode_manager.mode.value, "window_open": opened, "data_folder": str(DATA_DIR), "python": platform.python_version(),
                    "system": platform.platform()})
        return code
    rows = [("OpenPronto", version()),
            ("Ollama", ollama or f"not running at {LLM.host}"),
            ("Model", model + (" (not installed)" if ollama and not installed else "")),
            ("Cloud model", f"{cloud}, in use" if cloud else ""),
            ("Graphics card", specs.gpu_name + (f", {specs.vram_gb:g} GB" if specs.vram_gb else "")),
            ("Answers from", compute.where(model) if ollama else ""),
            ("Memory", f"{specs.ram_gb:g} GB"),
            ("Processor", specs.cpu_name),
            ("Offline mode", f"on ({net.reason})" if net.offline else "off"),
            ("This PC only", "on" if net.pc_only else "off"),
            ("Setup mode", mode_manager.mode.value),
            ("Window", "open" if opened else "closed"),
            ("Data", DATA_DIR),
            ("Python", f"{platform.python_version()}, {platform.platform()}")]
    for name, value in rows:
        if value:
            out(f"{name:<15}{one_line(value)}")
    return code


def _routines() -> list[Any]:
    """The saved routines. Not through the Scheduler, which writes the file when it starts."""
    from openpronto.agents import routines
    from openpronto.safety import sealed

    try:
        raw = sealed.read_json(routines.STORE)
    except FileNotFoundError:
        raw = routines.DEFAULTS
    except (OSError, ValueError) as e:
        raise Problem(f"The routines can't be read: {e}") from e
    found = []
    for r in raw if isinstance(raw, list) else []:
        try:
            one = routines.Routine(**{k: v for k, v in r.items() if k in routines.Routine.__dataclass_fields__})
        except (TypeError, AttributeError):
            continue
        one.spec = one.spec or routines.parse_schedule(one.schedule) or {"days": [], "times": []}
        found.append(one)
    return found


def cmd_routines(args: argparse.Namespace) -> int:
    from types import SimpleNamespace

    from openpronto.agents import routines

    have = _routines()
    if args.action == "list":
        if args.json:
            print_json([{"id": r.id, "name": r.name, "kind": r.kind, "when": routines.describe(r.spec), "enabled": r.enabled, "last_status": r.last_status} for r in have])
        else:
            out("\n".join(clean(r.line()) for r in have) or "No routines yet. Make one in Pronto's window.")
        return OK
    name = " ".join(args.name).strip()
    r = next((r for r in have if name.lower() in (r.id, r.name.lower())), None)
    if r is None:
        raise Problem(f"There is no routine called {one_line(name)}. You have: {', '.join(clean(r.name) for r in have) or 'none'}.", USAGE)
    if args.action in ("pause", "resume"):
        _needs_closed_window(f"{args.action.capitalize()} it")
        scheduler = routines.Scheduler(SimpleNamespace(), None, lambda *_a: None)
        out(clean(scheduler.set_enabled(r.name, args.action == "resume")))
        return OK
    model_to_use()
    note(f"Running {r.name} once, here. Web agents need the window, so this uses only Pronto's own tools.")
    typed = text = f"Scheduled routine: {r.name}\n\n{r.goal}"
    if "folder" in r.spec:
        text += f"\n\nThe files this is about:\n{r.spec['folder']}"          # a file's name can't approve anything
    with Session(routine=[r.spec["folder"]] if "folder" in r.spec else []) as session:
        result = session.ask(text, typed, [])
        if not result.stopped:
            session.host.show.finish(result.answer)
        _undo_hint(result)
        return result.code


def cmd_skills(args: argparse.Namespace) -> int:
    import shutil

    from openpronto.tools import skill_library as lib
    from openpronto.tools import skills

    if args.action != "list":
        try:
            return _one_skill(args)
        except lib.LibraryError as e:
            raise Problem(str(e), FAILED) from e
    off = skills.switched_off()
    rows = [{"name": s["name"], "about": s.get("description", ""), "added": bool(s.get("added")), "on": skills.slug(s["name"]) not in off} for s in skills.all_skills()]
    if args.json:
        print_json(rows)
        return OK
    width = max(40, shutil.get_terminal_size().columns) if is_console(sys.stdout) else 200
    for r in rows:
        line = f"{one_line(r['name'])}{'' if r['on'] else ' (off)'}: {one_line(r['about'])}"
        out(line if len(line) < width else line[:width - 4] + "...")
    if not rows:
        note("No skills yet. To see the library: openpronto skills search")
    return OK


def _one_skill(args: argparse.Namespace) -> int:
    """The commands for the skill library. ``add`` shows the text and what the skill may do, and asks."""
    from openpronto.tools import skill_library as lib
    from openpronto.tools import skills

    if args.action == "search" and args.online:
        return _search_online(args)
    if args.action in ("show", "add") and "/" in args.name:
        return _online_skill(args)
    if getattr(args, "allow", ""):
        raise Problem("--allow is for skills from ClawHub, which are named as author/skill. A skill of the library says itself what it needs.", USAGE)
    if args.action == "search":
        lib.library.load()
        found = lib.library.search(" ".join(args.words))
        if args.json:
            print_json([{k: e[k] for k in ("name", "version", "description", "category", "needs")} | {"state": lib.library.state(e)} for e in found])
            return OK
        for e in found:
            state = {"": "", "added": " (added)", "update": " (update ready)"}[lib.library.state(e)]
            out(clean(f"{e['name']}{state}\n  {e['description']}\n  {lib.needs_words(e['needs'])}"))
        if not found:
            note("No skill fits.")
        return OK
    name = args.name.strip().lower()
    if args.action in ("remove", "on", "off"):
        if name not in {s["slug"] for s in skills.added()}:
            raise Problem(f"You have added no skill called {one_line(name)}. openpronto skills shows them.", USAGE)
        if args.action == "remove":
            if not skills.remove(name):
                raise Problem(f"{one_line(name)} could not be removed.", FAILED)
        else:
            skills.switch(name, args.action == "on")
        out(f"{one_line(name)} is {'removed' if args.action == 'remove' else args.action}.")
        return OK
    lib.library.load()
    package = lib.library.fetch(name)
    out(clean(package.text))
    note(f"\n{package.name} {package.entry['version']} by {package.entry['author']}. {lib.needs_words(package.entry['needs'])}. Everything else is refused while it is in use.", "0")
    if args.action == "show":
        return OK
    if lib.library.state(package.entry) == "added":
        note("You have this version already.")
        return OK
    if why := lib.taken(name):
        raise Problem(why, FAILED)
    if package.before:
        note(f"\nWhat changes from {package.before['version']}:\n{package.changes}", "0")
        if package.more_needs:
            note(f"New: it now also wants to {'; '.join(lib.NEEDS[n][0] for n in package.more_needs)}.", "33")
    if not confirm("Update it?" if package.before else "Add this skill?"):
        note("Nothing was changed.")
        return NOT_APPROVED
    lib.library.add(package)
    out(f"{package.name} is updated." if package.before else f"{package.name} is added. Try: {one_line(package.entry['examples'][0])}")
    return OK


def _search_online(args: argparse.Namespace) -> int:
    from openpronto.tools import skills_online as hub

    found = hub.search(" ".join(args.words))
    if args.json:
        print_json([e | {"state": hub.state(e["owner"], e["slug"])} for e in found])
        return OK
    for e in found:
        state = " (added)" if hub.state(e["owner"], e["slug"]) else " (ClawHub marks it as suspicious)" if e["flagged"] else ""
        about = e["about"] if len(e["about"]) <= 200 else e["about"][:197] + "..."
        out(clean(f"{e['owner']}/{e['slug']}{state}\n  {about}\n  {e['downloads']:,} downloads"))
    note("These are from ClawHub, where anyone can publish. To read one: openpronto skills show author/skill" if found else "ClawHub found nothing. Try other words.")
    return OK


def _online_skill(args: argparse.Namespace) -> int:
    """Show or add a skill of ClawHub. Everything a person should know comes before the question, and Enter means no."""
    from openpronto.tools import skill_library as lib
    from openpronto.tools import skills_online as hub

    needs = [" ".join(n.lower().split()) for n in (getattr(args, "allow", "") or "").split(",") if n.strip()]
    if unknown := [n for n in needs if n not in hub.MAY]:
        raise Problem(f"--allow doesn't know {one_line(', '.join(unknown))}. It can be: {', '.join(hub.MAY)}. Separate several with commas.", USAGE)
    found = hub.look(*hub.split(args.name))
    out(clean(found.text))
    note(clean(f"\n{found.title} {found.version} by {found.owner} on ClawHub. {found.downloads:,} downloads. Licence: {found.licence or 'not stated'}. {hub.page(found.owner, found.slug)}"), "0")
    if found.left_out:
        note(clean(f"Left out, because Pronto keeps only the text of the guide: {', '.join(found.left_out)}."), "0")
    note("A stranger wrote this. ClawHub's checks found nothing bad, which doesn't prove that it is harmless.", "33")
    for one in found.warnings:
        note(clean(one), "33")
    if args.action == "show":
        return OK
    if why := hub.taken(found):
        raise Problem(why, FAILED)
    needs = needs if args.allow is not None else found.may
    if found.state == "added" and set(needs) == set(found.may):
        note("You have this version already.")
        return OK
    if found.state == "update":
        note(clean(f"\nWhat changes from {found.before['version']}:\n{found.changes}"), "0")
    note(f"While it is in use it may only {'; '.join([*(lib.NEEDS[n][0] for n in needs), 'write in the chat'])}." + ("" if needs else f" To allow more, use --allow with any of: {', '.join(hub.MAY)}."), "0")
    if "web" in needs and len({"read files", "change files"} & set(needs)):
        note("With both the web and your files, a bad skill could send away what it reads.", "33")
    if not confirm({"": "Add this skill?", "added": "Save this?", "update": "Update it?"}[found.state]):
        note("Nothing was changed.")
        return NOT_APPROVED
    name = hub.add(found, needs)
    out(f"{name} is {'updated' if found.before else 'added'}. Try: Use the {name} skill to ...")
    return OK


SETTINGS = {
    "check-work": "compare finished file jobs with your request (on, off)",
    "auto-route": "use another installed model for code or hard questions (on, off)",
    "remember-chats": "use notes from earlier chats and jobs (on, off)",
    "reply-style": "how long answers are (balanced, detailed)",
    "offline": "refuse every connection beyond this PC (on, off)",
    "this-pc-only": "nothing outside this PC can send Pronto a request (on; off only in the window)",
}


def cmd_security(args: argparse.Namespace) -> int:
    """What is encrypted, whether the log was changed, and what may use the network."""
    from openpronto.safety import audit, net_policy, sealed

    files, (good, lines, wrong), policy = sealed.status(), audit.verify(), net_policy.current()
    fine = good and sealed.available() and all(files.values())
    if args.json:
        print_json({"ok": fine, "encryption": sealed.available(), "files": files, "log": {"unchanged": good, "lines": lines, "problem": wrong},
                    "offline": policy.offline, "requests_from_this_pc_only": policy.pc_only})
        return 0 if fine else 1
    print(f"Encrypted on this PC: {sum(files.values())} of {len(files)} private files" + ("" if sealed.available() else ". Encryption is not installed: update Pronto."))
    for name in (n for n, on in files.items() if not on):
        print(f"  not encrypted yet: {name}. Close Pronto and open it again.")
    print(f"Security log: {lines} lines, unchanged" if good else f"Security log: CHANGED. {wrong}")
    print(f"Network: {'offline, only this PC' if policy.offline else 'online'}")
    print(f"Requests: {'from this PC only' if policy.pc_only else 'your own devices may connect'}")
    return 0 if fine else 1


def cmd_settings(args: argparse.Namespace) -> int:
    from openpronto.safety import net_policy
    from openpronto.tools import pc_tools
    from openpronto.core import settings

    route = pc_tools.routing_settings()
    now = {"check-work": route["check_work"], "auto-route": route["auto_route"], "remember-chats": settings.remember_chats, "reply-style": settings.reply_style,
           "offline": net_policy.offline(), "this-pc-only": net_policy.current().pc_only}
    name, value = args.name, args.value
    if name and name not in SETTINGS:
        raise Problem(f"The terminal has no setting called {one_line(name)}. It has: {', '.join(SETTINGS)}. The others are in Pronto's window.", USAGE)
    if value is None:
        shown = {k: ("on" if v else "off") if isinstance(v, bool) else clean(v) for k, v in now.items()}
        if args.json:
            print_json({name: now[name]} if name else now)
        elif name:
            out(shown[name])
        else:
            for k, about in SETTINGS.items():
                out(f"{k:<16}{shown[k]:<10}{about}")
        return OK
    choices = {"balanced": "balanced", "detailed": "detailed"} if name == "reply-style" else {"on": True, "off": False}
    if value.lower() not in choices:
        raise Problem(f"Use {' or '.join(choices)}.", USAGE)
    new = choices[value.lower()]
    if name == "this-pc-only" and not new:
        raise Problem("Turn that off in Pronto's window, under Settings. It opens Pronto to your other devices.", USAGE)
    _needs_closed_window("Change it")
    if name in ("offline", "this-pc-only"):
        if name == "offline" and not new and now["offline"] and not confirm("Turn offline mode off? Pronto can then connect to the internet, for example to search the web."):
            note("Nothing was changed.")
            return NOT_APPROVED
        changed, said = net_policy.set_user_offline(new) if name == "offline" else net_policy.set_pc_only(new)
        out(clean(said))
        return OK if changed else FAILED
    if name in ("remember-chats", "reply-style"):
        settings.set(name.replace("-", "_"), new)
    else:
        pc_tools.set_routing_setting(name.replace("-", "_"), new)
    out(f"{name} is now {value.lower()}.")
    return OK


# ------------------------------------------------------------------ the command line
EXAMPLES = """examples:
  openpronto ask "what is a symlink?"
  type log.txt | openpronto ask "what went wrong?"
  openpronto do "rename the photos here by date"
  openpronto code . "fix the failing test"

exit codes: 0 done, 1 failed or not finished, 2 wrong use, 3 no Ollama or
no model, 4 a step was not approved, 130 stopped with Ctrl+C"""


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="openpronto", allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter, epilog=EXAMPLES,
                                 description="Pronto, the assistant on your own PC, in a terminal.\nWithout a command it starts a conversation.")
    ap.add_argument("--version", action="store_true", help="show the version")
    sub = ap.add_subparsers(dest="command", metavar="command")

    def add(name: str, run: Callable[[argparse.Namespace], int], about: str, as_json: bool = True) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=about, description=about, allow_abbrev=False)
        p.set_defaults(run=run)
        if as_json:
            p.add_argument("--json", action="store_true", help="print JSON")
        return p

    def common(p: argparse.ArgumentParser, allow: bool = True) -> None:
        p.add_argument("--model", default="", help="use this installed model")
        if allow:
            p.add_argument("--allow-changes-in", metavar="FOLDER", default="",
                           help="don't ask before file changes in this folder. Commands, sending, deleting a whole folder and everything outside it are still asked, "
                                "and refused when nobody can answer")

    def no_input(p: argparse.ArgumentParser) -> None:
        p.add_argument("--no-input", action="store_true", help="don't read text from a pipe. For a script that leaves its input open")

    p = add("chat", cmd_chat, "have a conversation", as_json=False)
    p.add_argument("--continue", dest="go_on", action="store_true", help="go on with your last conversation in a terminal")
    common(p)
    for name, about in (("ask", "answer one question. Reads text that is piped in"), ("do", "do a job with files or this PC. Asks before it changes something")):
        p = add(name, cmd_ask, about)
        p.add_argument("question", nargs="*", metavar="text", help="what you want to know or have done")
        p.add_argument("--file", action="append", default=[], metavar="PATH", help="let Pronto read this file: text, PDF, Word or a picture. Can be repeated")
        no_input(p)
        common(p)
    p = add("code", cmd_code, "let the Coder work in a project folder. It edits without asking and runs the tests")
    p.add_argument("folder")
    p.add_argument("task", nargs="*")
    no_input(p)
    common(p, allow=False)

    p = add("models", cmd_models, "list, choose or download models")
    actions = p.add_subparsers(dest="action", metavar="action")
    p.set_defaults(action="list")
    actions.add_parser("list", help="the installed models").add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    actions.add_parser("use", help="use this one from now on").add_argument("name")
    actions.add_parser("pull", help="download one. Shows the size and asks first").add_argument("name")
    actions.add_parser("tune", help="measure a model on this PC and keep the fastest setting").add_argument("name", nargs="?")
    actions.add_parser("compute", help="use the processor only, or let Pronto choose").add_argument("where", nargs="?", choices=["auto", "cpu"])
    p = add("routines", cmd_routines, "list, run, pause or resume routines")
    actions = p.add_subparsers(dest="action", metavar="action")
    p.set_defaults(action="list")
    actions.add_parser("list", help="your routines").add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    for name, about in (("run", "run it once, now"), ("pause", "stop running it"), ("resume", "run it on schedule again")):
        actions.add_parser(name, help=about).add_argument("name", nargs="+")

    add("window", cmd_window, "open Pronto's window", as_json=False)
    add("status", cmd_status, "show Ollama, the model, this PC, versions and offline mode")
    p = add("skills", cmd_skills, "list, find, add or remove skills, the guides for a kind of task")
    actions = p.add_subparsers(dest="action", metavar="action")
    p.set_defaults(action="list")
    actions.add_parser("list", help="your skills").add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    p = actions.add_parser("search", help="search the skill library on the internet. Without words it shows all")
    p.add_argument("words", nargs="*")
    p.add_argument("--online", action="store_true", help="search ClawHub instead, a public website where anyone can publish skills. The words are sent to clawhub.ai")
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    p = actions.add_parser("add", help="add a skill from the library, or author/skill from ClawHub, or update it. Shows it and asks first")
    p.add_argument("name")
    p.add_argument("--allow", metavar="WHAT", help="what a skill from ClawHub may do besides writing in the chat: read files, change files, web, run code in the sandbox. Separate several with commas")
    for name, about in (("show", "show the text of a library skill, or of author/skill on ClawHub, and what it may do"),
                        ("remove", "delete an added skill"), ("on", "let Pronto use it"), ("off", "keep it, but don't use it")):
        actions.add_parser(name, help=about).add_argument("name")
    p = add("addons", cmd_addons, "list, add, update or remove the optional parts of Pronto")
    actions = p.add_subparsers(dest="action", metavar="action")
    p.set_defaults(action="list")
    actions.add_parser("list", help="what there is").add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    for name, about in (("add", "install it"), ("update", "bring it up to date"), ("remove", "uninstall it")):
        actions.add_parser(name, help=about).add_argument("name")
    p = add("update", cmd_update, "look for a newer Pronto", as_json=False)
    p.add_argument("--when-there-is-one", choices=("off", "tell", "install"), help="from now on: never look, tell you, or install it when Pronto closes")
    p = add("resume", cmd_resume, "carry on with a job that was cut off, or with the job with this id", as_json=False)
    p.add_argument("id", nargs="?", default="")
    p.add_argument("--list", action="store_true", help="show the jobs that were cut off")
    p.add_argument("--forget", action="store_true", help="don't carry on with it, and forget it")
    p.add_argument("--allow-changes-in", metavar="FOLDER", help="change files in this folder without asking")
    p = add("undo", cmd_undo, "take back the file changes of the last job, or of the job with this id", as_json=False)
    p.add_argument("id", nargs="?", default="")
    p.add_argument("--list", action="store_true", help="show what can be undone")
    add("security", cmd_security, "what is encrypted, and whether the security log was changed")
    p = add("settings", cmd_settings, "show the settings, or change one")
    p.add_argument("name", nargs="?", default="")
    p.add_argument("value", nargs="?")
    return ap


COMMANDS = ("window", "chat", "ask", "do", "code", "models", "status", "routines", "skills", "addons", "update", "undo", "resume", "security", "settings")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    _utf8()
    if argv[:1] == ["--version"]:
        out(f"OpenPronto {version()}")
        return OK
    if argv and not argv[0].startswith("-") and argv[0] not in COMMANDS:
        print(f'There is no command "{one_line(argv[0])[:60]}". To ask something: openpronto ask "..."\nCommands: {", ".join(COMMANDS)}', file=sys.stderr)
        return USAGE
    try:
        args = build_parser().parse_args(argv or ["chat"])
    except SystemExit as e:             # argparse has printed the help, or what is wrong
        return e.code if isinstance(e.code, int) else USAGE
    try:
        _start()
        from openpronto.safety import sealed

        if why := sealed.must_not_start():
            raise Problem(why)
        return args.run(args)
    except Problem as e:
        if getattr(args, "json", False):
            print_json({"error": clean(e).strip(), "exit_code": e.code})
        else:
            note(str(e), "33")
        return e.code
    except KeyboardInterrupt:
        note("\nStopped.")
        return STOPPED
    except BrokenPipeError:             # the reader, such as "more", was closed
        sys.stdout = open(os.devnull, "w", encoding="utf-8")        # or Python complains again when it flushes at the end
        return FAILED


if __name__ == "__main__":
    sys.exit(main())
